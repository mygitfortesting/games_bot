"""Тесты «Детективной логики»: клавиатуры, генерация и проверка версий.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: старт дела, сдача, верная и неверная версия, история
загадок и подпись сработавшей модели.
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
from games.riddle.ai import (
    RiddleRound,
    RiddleVerdict,
    check_riddle_attempt,
    generate_riddle,
)
from games.riddle.handler import (
    RiddleStates,
    riddle_router,
)
from games.riddle.keyboards import (
    RiddleButton,
    RiddleCb,
    riddle_menu_kb,
    riddle_round_kb,
    riddle_solving_kb,
)
from services.ai_client import SEED_WORDS

# Дело для тестов и данные FSM в том же виде, что сохраняет хендлер.
ROUND = RiddleRound(
    title="Тайна сейфа",
    question="Сейф был открыт ключом изнутри.",
    answer="Ключ уронили в вентиляцию.",
)
ROUND_PAYLOAD: dict[str, Any] = {
    "title": ROUND.title,
    "question": ROUND.question,
    "answer": ROUND.answer,
}
ROUND_DATA: dict[str, Any] = {
    "title": ROUND.title,
    "question": ROUND.question,
    "answer": ROUND.answer,
}
MODEL = "primary/test-model"

# Функции хендлера, которые подменяются в сценариях FSM.
GENERATE = "games.riddle.handler.generate_riddle"
CHECK = "games.riddle.handler.check_riddle_attempt"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``F.data`` и состояние FSM работают как в бою."""
    return riddle_router


# ---------------------------------------------------------------------------
# 1. Клавиатуры
# ---------------------------------------------------------------------------


def test_riddle_keyboards() -> None:
    """Меню ведёт в раздел логики, раунд и финал — в меню самой игры."""
    assert callbacks_of(riddle_menu_kb()) == {
        RiddleButton.START.cb,
        RiddleButton.RULES.cb,
        MainCb.MENU_LOGIC_LAB,
    }
    assert callbacks_of(riddle_round_kb()) == {
        RiddleButton.BACK.cb,
        RiddleButton.START.cb,
    }
    assert callbacks_of(riddle_solving_kb()) == {
        RiddleButton.BACK.cb,
        RiddleButton.GIVE_UP.cb,
    }
    assert "menu:main" not in callbacks_of(riddle_menu_kb())


def test_riddle_button_has_no_duplicate_start_signal() -> None:
    """Внутри RiddleButton нет двух кнопок с одинаковым сигналом."""
    callbacks = [button.cb for button in RiddleButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(RiddleButton, "NEXT")


# ---------------------------------------------------------------------------
# 2. Генерация и проверка через ИИ
# ---------------------------------------------------------------------------


async def test_generate_riddle_success(fake_ai: FakeAiInstaller) -> None:
    """Успешный разбор JSON детективной загадки."""
    client = fake_ai([ROUND_PAYLOAD])

    riddle = await generate_riddle()

    assert isinstance(riddle, RiddleRound)
    assert riddle.title == ROUND_PAYLOAD["title"]
    assert riddle.question == ROUND_PAYLOAD["question"]
    assert riddle.answer == ROUND_PAYLOAD["answer"]
    assert len(client.calls) == 1


async def test_generate_riddle_retry(fake_ai: FakeAiInstaller) -> None:
    """Ретрай при сбое структуры первой попытки."""
    good = {**ROUND_PAYLOAD, "title": "Дело о часах"}
    client = fake_ai([{"invalid": "data"}, good])

    riddle = await generate_riddle()

    assert riddle.title == good["title"]
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    ("is_correct", "reply", "expected"),
    [
        (True, "Блестяще! Вы разгадали тайну.", True),
        (False, "Неверно. Логика не сходится.", False),
    ],
)
async def test_check_riddle_attempt_parses_verdict(
    is_correct: bool,
    reply: str,
    expected: bool,
    fake_ai: FakeAiInstaller,
) -> None:
    """Оценка догадки парсится в RiddleVerdict без потери разбора."""
    fake_ai([{"is_correct": is_correct, "reply": reply}])

    verdict = await check_riddle_attempt(
        riddle={"question": "q", "answer": "a"},
        user_guess="ложная догадка",
        attempt_num=2,
    )

    assert isinstance(verdict, RiddleVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == reply


async def test_generate_riddle_forbids_repeats_and_is_creative(
    fake_ai: FakeAiInstaller,
) -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    client = fake_ai([ROUND_PAYLOAD])

    await generate_riddle(exclude_items=["Тайна сейфа", "Алиби под дождём"])

    prompt = client.calls[0].user_prompt
    assert "Тайна сейфа; Алиби под дождём" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert any(word in prompt for word in SEED_WORDS)
    assert client.calls[0].temperature == 1.0


async def test_check_riddle_attempt_uses_low_temperature(
    fake_ai: FakeAiInstaller,
) -> None:
    """Проверка версии идёт при temperature=0.2 (стабильнее)."""
    client = fake_ai([{"is_correct": False, "reply": "мимо"}])

    await check_riddle_attempt(
        riddle={"question": "q", "answer": "a"},
        user_guess="попытка",
        attempt_num=1,
    )

    assert client.calls[0].temperature == 0.2


# ---------------------------------------------------------------------------
# 3. Хендлеры и FSM
# ---------------------------------------------------------------------------


async def test_start_riddle_handler(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Старт: загадка уходит в FSM, а игрок получает дело и сборку ответа."""
    stub.async_function(GENERATE, result=ROUND)

    pressed = await event_router.callback(router, RiddleCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["riddle_round"]["title"] == ROUND.title
    assert data["attempts"] == 0
    assert await fsm_state.get_state() == RiddleStates.solving.state
    text = pressed.message.answers[-1]
    assert ROUND.title in text
    assert ROUND.question in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        riddle_solving_kb()
    )


async def test_give_up_riddle_handler(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Сдача: каноническая разгадка правит сообщение, FSM сбрасывается."""
    state = fsm_context({"riddle_round": ROUND_DATA}, RiddleStates.solving)

    pressed = await event_router.callback(router, RiddleCb.GIVE_UP, state)

    assert await state.get_state() is None
    assert ROUND_DATA["answer"] in pressed.message.edits[-1]
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(riddle_round_kb())


async def test_process_riddle_guess_correct(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Верная версия: сброс FSM, похвала судьи и каноническая разгадка."""
    state = fsm_context(
        {"riddle_round": ROUND_DATA, "attempts": 2}, RiddleStates.solving
    )
    verdict = RiddleVerdict(is_correct=True, reply="Блестяще! Дело закрыто.")
    stub.async_function(CHECK, result=verdict)

    message = await event_router.message(router, "Ключ в вентиляции", state)

    assert await state.get_state() is None
    text = message.answers[-1]
    assert "Попыток: 3" in text
    # Похвала ведущего и каноническая разгадка из FSM идут в одном сообщении.
    assert verdict.reply in text
    assert ROUND_DATA["answer"] in text


async def test_process_riddle_guess_wrong(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Неверная версия: попытка увеличивается, состояние FSM активно."""
    state = fsm_context(
        {"riddle_round": ROUND_DATA, "attempts": 0}, RiddleStates.solving
    )
    stub.async_function(CHECK, result=RiddleVerdict(is_correct=False, reply="Неверно."))

    message = await event_router.message(router, "Неверная версия", state)

    assert await state.get_state() == RiddleStates.solving.state
    assert (await state.get_data())["attempts"] == 1
    assert "Попытка #1" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(riddle_solving_kb())


async def test_guess_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Пустой FSM: состояние снимается, игрок начинает дело заново."""
    state = fsm_context({}, RiddleStates.solving)
    check = stub.async_function(CHECK)

    message = await event_router.message(router, "версия", state)

    check.assert_not_awaited()
    assert await state.get_state() is None
    assert "не найдено" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(riddle_menu_kb())


async def test_rule_riddle_handler(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Показ правил редактирует сообщение и показывает клавиатуру раунда."""
    pressed = await event_router.callback(router, RiddleCb.RULES, fsm_state)

    assert "Правила игры «Детективная логика»" in pressed.message.edits[-1]
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(riddle_round_kb())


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
async def test_start_riddle_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе, и при ошибке генерации дела."""
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(router, RiddleCb.START, fsm_state, message)
    else:
        await event_router.callback(router, RiddleCb.START, fsm_state, message)

    assert message.deleted == 1
    assert (await fsm_state.get_state() is None) is failed


async def test_start_riddle_passes_history_and_updates_it(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История уходит в генератор, пополняется и не затирается при новом деле."""
    await fsm_state.update_data({"riddle_history": ["Старая загадка"]})
    fresh = RiddleRound(
        title="Новое дело",
        question="Новая загадка",
        answer="Ответ",
        model_name=MODEL,
    )
    generate = stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(router, RiddleCb.START, fsm_state)

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Старая загадка"]
    data = await fsm_state.get_data()
    assert data["riddle_history"] == ["Старая загадка", "Новая загадка"]
    # Подпись сработавшей модели выводится в конце сообщения с делом.
    assert f"🤖 <code>{MODEL}</code>" in pressed.message.answers[-1]


async def test_riddle_history_keeps_last_fifteen_riddles(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История обрезается до 15 последних загадок."""
    previous = [f"загадка{index}" for index in range(15)]
    await fsm_state.update_data({"riddle_history": previous})
    stub.async_function(
        GENERATE,
        result=RiddleRound(title="Т", question="новая", answer="О"),
    )

    pressed = await event_router.callback(router, RiddleCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["riddle_history"] == previous[1:] + ["новая"]
    assert "новая" in pressed.message.answers[-1]
