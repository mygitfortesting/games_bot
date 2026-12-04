"""Тесты «Загадок Старца Фура»: клавиатуры, генерация и проверка ответов.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь только механика игры: старт загадки, сдача, верная и неверная отгадка
и история раундов. Подпись модели, удаление плашки «⏳», HTML-экранирование
и сценарии потери FSM проверяются общими тестами на все игры.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    assert_history_extended,
    callbacks_of,
)

from common_keyboards import MainCb
from games.fort.ai import (
    FortRound,
    FortVerdict,
    check_fort_attempt,
    generate_fort_riddle,
)
from games.fort.handler import (
    FortStates,
    fort_router,
)
from games.fort.keyboards import (
    FortButton,
    FortCb,
    fort_menu_kb,
    fort_round_kb,
    fort_solving_kb,
)
from services.ai_client import (
    DEFAULT_TEMPERATURE_CHECK,
    DEFAULT_TEMPERATURE_GENERATE,
)

# Загадка и данные FSM в том виде, в каком их сохраняет хендлер.
ROUND = FortRound(
    riddle="Я иду за тобой по пятам в ясный день, но исчезаю во тьме.",
    answer="Тень.",
)
ROUND_DATA: dict[str, Any] = {"riddle": ROUND.riddle, "answer": ROUND.answer}

# Функции хендлера, которые подменяются в сценариях FSM.
GENERATE = "games.fort.handler.generate_fort_riddle"
CHECK = "games.fort.handler.check_fort_attempt"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``F.data`` и состояние FSM работают как в бою."""
    return fort_router


# ---------------------------------------------------------------------------
# 1. Клавиатуры
# ---------------------------------------------------------------------------


def test_fort_keyboards() -> None:
    """Меню ведёт в раздел логики, внутренние окна — в меню самой игры."""
    assert callbacks_of(fort_menu_kb()) == {
        FortButton.START.cb,
        FortButton.RULES.cb,
        MainCb.MENU_LOGIC_LAB,
    }
    assert callbacks_of(fort_round_kb()) == {FortButton.BACK.cb, FortButton.START.cb}
    assert callbacks_of(fort_solving_kb()) == {
        FortButton.BACK.cb,
        FortButton.GIVE_UP.cb,
    }


# ---------------------------------------------------------------------------
# 2. Генерация и проверка через ИИ
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("payload", [ROUND_DATA], ids=["success"])
async def test_generate_fort_riddle_parses_json(
    payload: dict[str, Any],
    fake_ai: FakeAiInstaller,
) -> None:
    """Загадка собирается из корректного JSON-ответа модели."""
    client = fake_ai([payload])

    riddle = await generate_fort_riddle()

    assert isinstance(riddle, FortRound)
    assert riddle.riddle == ROUND.riddle
    assert riddle.answer == ROUND.answer
    assert len(client.calls) == 1


async def test_generate_fort_riddle_retry(fake_ai: FakeAiInstaller) -> None:
    """При неполной структуре в первой попытке генерация повторяется."""
    client = fake_ai([{"invalid": "data"}, ROUND_DATA])

    riddle = await generate_fort_riddle()

    assert riddle.riddle == ROUND.riddle
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    ("is_correct", "reply", "expected"),
    [
        (True, "Ключ от башни твой! Ты разгадал тайну времени.", True),
        (False, "Неверно, путник. Подумай ещё раз над метафорой.", False),
    ],
)
async def test_check_fort_attempt_parses_verdict(
    is_correct: bool,
    reply: str,
    expected: bool,
    fake_ai: FakeAiInstaller,
) -> None:
    """Оценка ответа игрока парсится в FortVerdict при стабильной temperature."""
    client = fake_ai([{"is_correct": is_correct, "reply": reply}])

    verdict = await check_fort_attempt(
        round_data={"riddle": "r", "answer": "Время"},
        user_guess="ветер",
        attempt_num=1,
    )

    assert isinstance(verdict, FortVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == reply
    assert client.calls[0].temperature == DEFAULT_TEMPERATURE_CHECK


async def test_generate_fort_riddle_forbids_repeats_and_is_creative(
    fake_ai: FakeAiInstaller,
) -> None:
    """Запрет на повтор и творческая температура попадают в запрос генерации."""
    client = fake_ai([ROUND_DATA])

    await generate_fort_riddle(exclude_items=["Тень", "Время"])

    prompt = client.calls[0].user_prompt
    assert "Тень, Время" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert client.calls[0].temperature == DEFAULT_TEMPERATURE_GENERATE


# ---------------------------------------------------------------------------
# 3. Хендлеры и FSM
# ---------------------------------------------------------------------------


async def test_start_fort_handler(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Старт раунда: загадка в FSM, состояние решения и текст со загадкой."""
    stub.async_function(GENERATE, result=ROUND)

    pressed = await event_router.callback(router, FortCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["fort_round"]["riddle"] == ROUND.riddle
    assert data["attempts"] == 0
    assert await fsm_state.get_state() == FortStates.solving.state
    assert ROUND.riddle in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        fort_solving_kb()
    )


async def test_give_up_fort_handler(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Сдача: сброс FSM и раскрытие канонического ответа сообщением."""
    state = fsm_context({"fort_round": ROUND_DATA}, FortStates.solving)

    pressed = await event_router.callback(router, FortCb.GIVE_UP, state)

    assert await state.get_state() is None
    assert ROUND_DATA["answer"] in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        fort_round_kb()
    )


async def test_process_fort_guess_correct(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Верный ответ: сброс FSM, похвала ведущего и сохранённая разгадка."""
    state = fsm_context({"fort_round": ROUND_DATA, "attempts": 1}, FortStates.solving)
    verdict = FortVerdict(
        is_correct=True, reply="Великолепно! Ты получаешь ключ форта."
    )
    stub.async_function(CHECK, result=verdict)

    message = await event_router.message(router, "Тень", state)

    assert await state.get_state() is None
    text = message.answers[-1]
    assert "Попыток: 2" in text
    # Похвала ведущего и каноническая разгадка из FSM идут в одном сообщении.
    assert verdict.reply in text
    assert ROUND_DATA["answer"] in text


async def test_process_fort_guess_wrong(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Неверный ответ: попытка увеличивается, состояние FSM активно."""
    state = fsm_context({"fort_round": ROUND_DATA, "attempts": 0}, FortStates.solving)
    stub.async_function(CHECK, result=FortVerdict(is_correct=False, reply="Неверно."))

    message = await event_router.message(router, "Неверно", state)

    assert await state.get_state() == FortStates.solving.state
    assert (await state.get_data())["attempts"] == 1
    assert "Попытка #1" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(fort_solving_kb())


async def test_guess_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Пустой FSM: состояние снимается, игрок входит в башню заново."""
    state = fsm_context({}, FortStates.solving)
    check = stub.async_function(CHECK)

    message = await event_router.message(router, "Тень", state)

    check.assert_not_awaited()
    assert await state.get_state() is None
    assert "устарела" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(fort_menu_kb())


async def test_rule_fort_handler(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Показ правил редактирует сообщение и показывает клавиатуру раунда."""
    pressed = await event_router.callback(router, FortCb.RULES, fsm_state)

    assert "Правила игры «Загадки Старца Фура»" in pressed.message.edits[-1]
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(fort_round_kb())


# ---------------------------------------------------------------------------
# 4. История раундов
# ---------------------------------------------------------------------------


async def test_start_fort_passes_history_and_updates_it(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История загадок уходит в генератор, но при старте раунда не затирается."""
    await fsm_state.update_data({"fort_history": ["Тень", "Время"]})
    fresh = FortRound(riddle="Загадка", answer="Эхо")
    generate = stub.async_function(GENERATE, result=fresh)

    await event_router.callback(router, FortCb.START, fsm_state)

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Тень", "Время"]
    await assert_history_extended(fsm_state, "fort_history", ["Тень", "Время"], "Эхо")
