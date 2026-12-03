"""Тесты «Тренажёра смелости»: кейс клиента, оценка супервизора и FSM.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: старт кейса, ожидание текстового ответа и разбор.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeMessage,
    Stubber,
    callbacks_of,
    make_message,
)

from games.courage.ai import CourageFeedback, CourageRound
from games.courage.handler import CourageStates, courage_router
from games.courage.keyboards import CourageButton, CourageCb, courage_round_kb

# Кейс клиента и разбор супервизора с тремя шкалами.
ROUND = CourageRound(
    client_phrase="Я не могу уйти с плохой работы.",
    hidden_contradiction="Уход читается как провал, а не как свобода.",
    constraint="без вопросов",
    task="Ответь одной фразой в духе Фарелли",
    model_name="primary/test-model",
)
ROUND_DATA: dict[str, Any] = {
    "client_phrase": ROUND.client_phrase,
    "hidden_contradiction": ROUND.hidden_contradiction,
    "constraint": ROUND.constraint,
    "task": ROUND.task,
}
FEEDBACK = CourageFeedback(
    unexpectedness=7,
    contradiction_hit=8,
    contact_dosage=6,
    review="Сработала неожиданность.",
    example_reply="А если это не провал, а поступок?",
)

# Функции хендлера, которые подменяются в FSM-сценариях.
GENERATE = "games.courage.handler.generate_courage_round"
EVALUATE = "games.courage.handler.evaluate_courage_reply"

# Текст LLM с «<» / «>», который ломал разметку Telegram.
TRICKY = "если a < b и id <> 0"
ESCAPED = "a &lt; b и id &lt;&gt; 0"


@pytest.fixture
def router() -> Router:
    """Роутер «Тренажёра смелости»: фильтры ``F.data`` и FSM работают как в бою."""
    return courage_router


def test_courage_inner_screens_return_to_game() -> None:
    """Правила, активный кейс и разбор возвращают в меню игры."""
    callbacks = callbacks_of(courage_round_kb())

    assert callbacks == {CourageButton.BACK.cb, CourageButton.START.cb}
    assert CourageButton.BACK.cb == "lab:courage"
    assert "menu:main" not in callbacks


async def test_start_courage_saves_case_and_waits_for_reply(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Старт: кейс в FSM, состояние ожидания ответа и реплика клиента игроку."""
    stub.async_function(GENERATE, result=ROUND)

    callback = await event_router.callback(router, CourageCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["courage_round"]["client_phrase"] == ROUND.client_phrase
    assert await fsm_state.get_state() == CourageStates.waiting_reply.state
    text = callback.message.answers[-1]
    assert ROUND.client_phrase in text
    assert ROUND.constraint in text
    assert ROUND.task in text
    assert "primary/test-model" in text


async def test_courage_reply_gets_supervisor_review(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Текстовый ответ в waiting_reply оценивается, FSM сбрасывается."""
    await fsm_state.update_data({"courage_round": ROUND_DATA})
    await fsm_state.set_state(CourageStates.waiting_reply)
    evaluate = stub.async_function(EVALUATE, result=FEEDBACK)

    message = await event_router.message(
        router, "А это провал или поступок?", fsm_state
    )

    assert evaluate.await_args is not None
    assert await fsm_state.get_state() is None
    text = message.answers[-1]
    assert "7/10" in text and "8/10" in text and "6/10" in text
    assert ROUND.hidden_contradiction in text
    assert FEEDBACK.review in text
    assert FEEDBACK.example_reply in text


async def test_courage_reply_ignored_outside_waiting_state(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Без состояния waiting_reply текст игрока не запускает оценку."""
    await fsm_state.update_data({"courage_round": ROUND_DATA})
    evaluate = stub.async_function(EVALUATE, result=FEEDBACK)

    message: FakeMessage = await event_router.message(
        router, "случайный текст", fsm_state
    )

    evaluate.assert_not_awaited()
    assert message.answers == []


async def test_courage_reply_without_case_resets_state(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Кейс потерян из FSM — состояние снимается и игрок просит новый случай."""
    await fsm_state.set_state(CourageStates.waiting_reply)
    evaluate = stub.async_function(EVALUATE, result=FEEDBACK)

    message = await event_router.message(router, "мой ответ", fsm_state)

    evaluate.assert_not_awaited()
    assert await fsm_state.get_state() is None
    assert "устарел" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(courage_round_kb())


@pytest.mark.parametrize(
    "generate",
    [
        pytest.param({"result": ROUND}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_start_courage_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе, и при ошибке генерации кейса."""
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(router, CourageCb.START, fsm_state, message)
    else:
        await event_router.callback(router, CourageCb.START, fsm_state, message)

    assert message.deleted == 1
    state = await fsm_state.get_state()
    assert (state == CourageStates.waiting_reply.state) is not failed


@pytest.mark.parametrize(
    "evaluate",
    [
        pytest.param({"result": FEEDBACK}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_courage_review_removes_status_plate(
    evaluate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» разбора удаляется и при успехе, и при ошибке модели."""
    await fsm_state.update_data({"courage_round": ROUND_DATA})
    await fsm_state.set_state(CourageStates.waiting_reply)
    stub.async_function(EVALUATE, **evaluate)
    message = make_message("мой ответ")

    if "error" in evaluate:
        with pytest.raises(RuntimeError):
            await event_router.message(router, "мой ответ", fsm_state, fake=message)
    else:
        await event_router.message(router, "мой ответ", fsm_state, fake=message)

    assert message.deleted == 1


async def test_courage_review_escapes_llm_text(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Разбор и пример супервизора экранируются в HTML-сообщении."""
    tricky_round = {**ROUND_DATA, "hidden_contradiction": TRICKY}
    await fsm_state.update_data({"courage_round": tricky_round})
    await fsm_state.set_state(CourageStates.waiting_reply)
    stub.async_function(
        EVALUATE,
        result=CourageFeedback(
            unexpectedness=7,
            contradiction_hit=8,
            contact_dosage=6,
            review=TRICKY,
            example_reply=TRICKY,
        ),
    )

    message = await event_router.message(router, "мой ответ", fsm_state)

    assert message.answers[-1].count(ESCAPED) == 3


async def test_rule_courage_edits_message(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Правила редактируют сообщение и описывают три шкалы разбора."""
    callback = await event_router.callback(router, CourageCb.RULES, fsm_state)

    rules = callback.message.edits[-1]
    assert "Тренажёра смелости" in rules
    assert "Неожиданность" in rules
    assert callbacks_of(callback.message.markups[-1]) == callbacks_of(
        courage_round_kb()
    )
