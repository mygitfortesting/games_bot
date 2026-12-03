"""Тесты «Загадок Старца Фура»: клавиатуры, генерация и проверка ответов.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: старт загадки, сдача, верная и неверная отгадка,
история и подпись сработавшей модели.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FakeMessage,
    FsmContextFactory,
    Stubber,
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

# Загадка и данные FSM в том виде, в каком их сохраняет хендлер.
ROUND = FortRound(
    riddle="Я иду за тобой по пятам в ясный день, но исчезаю во тьме.",
    answer="Тень.",
)
ROUND_PAYLOAD: dict[str, Any] = {"riddle": ROUND.riddle, "answer": ROUND.answer}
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


def test_fort_button_has_no_duplicate_start_signal() -> None:
    """Внутри FortButton нет двух кнопок с одинаковым сигналом."""
    callbacks = [button.cb for button in FortButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(FortButton, "NEXT")


# ---------------------------------------------------------------------------
# 2. Генерация и проверка через ИИ
# ---------------------------------------------------------------------------


async def test_generate_fort_riddle_success(fake_ai: FakeAiInstaller) -> None:
    """Успешная генерация образной загадки Старца Фура."""
    client = fake_ai([ROUND_PAYLOAD])

    riddle = await generate_fort_riddle()

    assert isinstance(riddle, FortRound)
    assert riddle.riddle == ROUND_PAYLOAD["riddle"]
    assert riddle.answer == ROUND_PAYLOAD["answer"]
    assert len(client.calls) == 1


async def test_generate_fort_riddle_retry(fake_ai: FakeAiInstaller) -> None:
    """Ретрай при неполной структуре в первой попытке."""
    good = {
        "riddle": "Я рождаюсь от огня, но боюсь дыхания ветра.",
        "answer": "Тень или дым.",
    }
    client = fake_ai([{"invalid": "data"}, good])

    riddle = await generate_fort_riddle()

    assert riddle.riddle == good["riddle"]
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
    """Оценка ответа игрока парсится в FortVerdict без потери разбора."""
    fake_ai([{"is_correct": is_correct, "reply": reply}])

    verdict = await check_fort_attempt(
        round_data={"riddle": "r", "answer": "Время"},
        user_guess="ветер",
        attempt_num=1,
    )

    assert isinstance(verdict, FortVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == reply


async def test_generate_fort_riddle_forbids_repeats_and_is_creative(
    fake_ai: FakeAiInstaller,
) -> None:
    """Запрет на повтор и temperature=1.0 попадают в запрос генерации."""
    client = fake_ai([ROUND_PAYLOAD])

    await generate_fort_riddle(exclude_items=["Тень", "Время"])

    prompt = client.calls[0].user_prompt
    assert "Тень, Время" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert client.calls[0].temperature == 1.0


async def test_check_fort_attempt_uses_low_temperature(
    fake_ai: FakeAiInstaller,
) -> None:
    """Проверка ответа идёт при temperature=0.2 (стабильнее)."""
    client = fake_ai([{"is_correct": False, "reply": "мимо"}])

    await check_fort_attempt(
        round_data={"riddle": "r", "answer": "Время"},
        user_guess="ветер",
        attempt_num=1,
    )

    assert client.calls[0].temperature == 0.2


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
# 4. Статусная плашка, история и подпись модели
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "generate",
    [
        pytest.param({"result": ROUND}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_start_fort_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе, и при ошибке генерации загадки."""
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(router, FortCb.START, fsm_state, message)
    else:
        await event_router.callback(router, FortCb.START, fsm_state, message)

    assert message.deleted == 1
    assert (await fsm_state.get_state() is None) is failed


async def test_start_fort_passes_history_and_updates_it(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История ответов уходит в генератор, но при старте раунда не затирается."""
    await fsm_state.update_data({"fort_history": ["Тень", "Время"]})
    fresh = FortRound(riddle="Загадка", answer="Эхо", model_name="primary/test-model")
    generate = stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(router, FortCb.START, fsm_state)

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Тень", "Время"]
    data = await fsm_state.get_data()
    assert data["fort_history"] == ["Тень", "Время", "Эхо"]
    assert "🤖 <code>primary/test-model</code>" in pressed.message.answers[-1]
