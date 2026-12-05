"""Тесты «Эхо-механизма»: клавиатуры, вердикт и прогон сценария через роутер.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и
``conftest.py``; здесь только механика игры: раунд от ИИ, сохранение в FSM,
вердикт по номеру и замена раунда при повторном старте. Подпись модели,
удаление плашки «⏳» и HTML-экранирование проверяются общими тестами на все игры.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import EventRouter, FsmContextFactory, Stubber, callbacks_of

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
    """Клавиатура ответа: номер на каждый вариант плюс навигация раунда."""
    markup = lab_echo_answer_keyboard(ROUND.options)

    numbers = {EchoCallback(choice=index).pack() for index in range(2)}
    assert callbacks_of(markup) == numbers | {EchoButton.BACK.cb, EchoButton.START.cb}


async def test_menu_start_and_restart_replaces_round(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Открыть игру → старт → повторный старт: новый раунд заменяет прежний в FSM."""
    stub.async_function(GENERATE, result=ROUND)

    # Сигнал открытия игры (MainCb.LAB_ECHO) подхватывает экран из bot.py.
    started = await event_router.callback(router, EchoCb.START, fsm_state)
    data = await fsm_state.get_data()
    assert data["echo_round"]["options"] == ROUND.options
    text = started.message.answers[-1]
    assert ROUND.phrases[0] in text
    assert ROUND.options[1] in text
    assert callbacks_of(started.message.answer_markups[-1]) == callbacks_of(
        lab_echo_answer_keyboard(ROUND.options)
    )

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


async def test_echo_answer_rejects_stale_index(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Номер от старого раунда не роняет игру: подсказка вместо IndexError."""
    state = fsm_context({"echo_round": ROUND_DATA})

    callback = await event_router.callback(
        router, EchoCallback(choice=99).pack(), state
    )

    assert "больше нет" in callback.message.answers[-1]
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        echo_round_kb()
    )


async def test_rule_echo_edits_message(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Правила редактируют текущее сообщение и показывают клавиатуру раунда."""
    callback = await event_router.callback(router, EchoCb.RULES, fsm_state)

    assert "Правила и механика игры «Эхо»" in callback.message.edits[-1]
    assert callbacks_of(callback.message.markups[-1]) == callbacks_of(echo_round_kb())
