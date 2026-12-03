"""Тесты «Эхо-механизма»: клавиатуры, вердикт и прогон сценария через роутер.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: раунд от ИИ, сохранение в FSM, вердикт по номеру и
удаление статусной плашки «⏳» при успехе и ошибке модели.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
)

from games.echo.ai import EchoRound
from games.echo.handler import echo_router
from games.echo.keyboards import (
    EchoButton,
    EchoCallback,
    EchoCb,
    echo_round_kb,
    lab_echo_answer_keyboard,
)

# Раунд с правильным механизмом под индексом 0.
ROUND_PAYLOAD: dict[str, Any] = {
    "phrases": ["ф1", "ф2"],
    "options": ["механизм А", "механизм Б"],
    "correct_index": 0,
    "explanation": "разбор механизма",
}
ROUND = EchoRound(**ROUND_PAYLOAD)
MODEL = "primary/test-model"
ROUND_DATA = {**ROUND_PAYLOAD, "model_name": MODEL}

# Имитация текста LLM, в котором «<» и «>» ломали разметку Telegram.
TRICKY = "если a < b и id <> 0"
ESCAPED = "a &lt; b и id &lt;&gt; 0"

# Функция генерации раунда: сюда прокладывается подмена через ``stub``.
GENERATE = "games.echo.handler.generate_echo_round"


@pytest.fixture
def router() -> Router:
    """Роутер «Эха»: фильтры ``F.data`` и ``EchoCallback`` работают как в бою."""
    return echo_router


def test_echo_inner_screens_return_to_game() -> None:
    """Правила и разбор возвращают в меню игры, а не в главное меню."""
    callbacks = callbacks_of(echo_round_kb())

    assert callbacks == {EchoButton.BACK.cb, EchoButton.START.cb}
    assert "menu:main" not in callbacks


def test_echo_answer_keyboard_numbers() -> None:
    """Клавиатура ответа: номер на каждый вариант плюс ряд навигации."""
    markup = lab_echo_answer_keyboard(ROUND.options)
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    numbers = {EchoCallback(choice=index).pack() for index in range(2)}
    assert callbacks_of(markup) == numbers | {EchoButton.BACK.cb, EchoButton.START.cb}
    assert rows == [["1", "2"], [EchoButton.BACK.text, EchoButton.START.text]]


async def test_start_echo_saves_round_and_sends_case(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Старт: раунд уходит в FSM, а игрок получает фразы и варианты ответа."""
    stub.async_function(GENERATE, result=ROUND)

    callback = await event_router.callback(router, EchoCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["echo_round"]["options"] == ROUND.options
    text = callback.message.answers[-1]
    assert ROUND.phrases[0] in text
    assert ROUND.options[1] in text
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        lab_echo_answer_keyboard(ROUND.options)
    )


@pytest.mark.parametrize(
    ("choice", "header", "revealed"),
    [
        (0, "Верно", "механизм А"),
        (1, "Не совсем", "Правильный ответ"),
    ],
)
async def test_echo_answer_verdict(
    choice: int,
    header: str,
    revealed: str,
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Верный выбор — «Верно», неверный — раскрытие правильного приёма."""
    state = fsm_context({"echo_round": ROUND_DATA})

    callback = await event_router.callback(
        router, EchoCallback(choice=choice).pack(), state
    )

    text = callback.message.answers[-1]
    assert header in text
    assert revealed in text
    assert ROUND_DATA["explanation"] in text
    assert f"🤖 <code>{MODEL}</code>" in text


@pytest.mark.parametrize(("model_name", "has_footer"), [(MODEL, True), ("", False)])
async def test_echo_answer_model_footer(
    model_name: str,
    has_footer: bool,
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Подпись модели в разборе есть только при известном названии модели."""
    state = fsm_context({"echo_round": {**ROUND_PAYLOAD, "model_name": model_name}})

    callback = await event_router.callback(router, EchoCallback(choice=0).pack(), state)

    assert ("🤖" in callback.message.answers[-1]) is has_footer


async def test_echo_answer_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Пустой FSM (бот перезапущен) даёт подсказку начать раунд заново."""
    callback = await event_router.callback(
        router, EchoCallback(choice=0).pack(), fsm_state
    )

    assert "устарел" in callback.message.answers[-1]
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        echo_round_kb()
    )


async def test_echo_answer_escapes_llm_text(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Разбор ответа экранирует текст LLM и не ломает HTML-разметку."""
    state = fsm_context(
        {
            "echo_round": {
                "phrases": [TRICKY],
                "options": [TRICKY],
                "correct_index": 0,
                "explanation": TRICKY,
            }
        }
    )

    callback = await event_router.callback(router, EchoCallback(choice=0).pack(), state)

    text = callback.message.answers[-1]
    assert ESCAPED in text
    assert TRICKY not in text


async def test_rule_echo_edits_message(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Правила редактируют текущее сообщение и показывают клавиатуру раунда."""
    callback = await event_router.callback(router, EchoCb.RULES, fsm_state)

    assert "Правила и механика игры «Эхо»" in callback.message.edits[-1]
    assert callbacks_of(callback.message.markups[-1]) == callbacks_of(echo_round_kb())


@pytest.mark.parametrize(
    "generate",
    [
        pytest.param({"result": ROUND}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_start_echo_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе ИИ, и когда модель вернула ошибку.

    ``FakeMessage.answer`` возвращает сам себя, поэтому статусная плашка и
    сообщение раунда — один и тот же мок: удаление видно по счётчику.
    """
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(router, EchoCb.START, fsm_state, message)
    else:
        await event_router.callback(router, EchoCb.START, fsm_state, message)

    assert message.deleted == 1
    data = await fsm_state.get_data()
    assert ("echo_round" in data) is not failed


async def test_new_echo_round_replaces_previous_one(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Повторный старт перезаписывает раунд в FSM новыми вариантами."""
    stub.async_function(GENERATE, result=ROUND)
    await event_router.callback(router, EchoCb.START, fsm_state)
    fresh = EchoRound(
        phrases=["н1", "н2"],
        options=["новый", "старый"],
        correct_index=1,
        explanation="новый разбор",
    )
    stub.async_function(GENERATE, result=fresh)

    await event_router.callback(router, EchoCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["echo_round"]["options"] == ["новый", "старый"]
    assert data["echo_round"]["correct_index"] == 1
