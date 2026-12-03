"""Тесты «Детектора манипуляций»: двухшаговый раунд, разбор и история FSM.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: выбор приёма, ожидание ответа, пропуск шага и история
сыгранных реплик.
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

from games.manipulation.ai import (
    OPTIONS_COUNT,
    ManipulationReview,
    ManipulationRound,
    evaluate_manipulation_reply,
    generate_manipulation_round,
)
from games.manipulation.handler import (
    HISTORY_KEY,
    ROUND_KEY,
    ManipulationStates,
    manipulation_router,
)
from games.manipulation.keyboards import (
    ManipulationButton,
    ManipulationCallback,
    manipulation_answers_kb,
    manipulation_replying_kb,
    manipulation_round_kb,
)

# Раунд: правильный приём под индексом 1.
ROUND_PAYLOAD: dict[str, Any] = {
    "context": "Коллега просит прикрыть его отчёт.",
    "quote": "Ну ты же не хочешь, чтобы меня уволили?",
    "options": ["Обесценивание", "Эмоциональный шантаж", "Газлайтинг", "Долг"],
    "correct_index": 1,
    "explanation": "Давление на страх потери и чувство долга.",
    "healthy_reply": "Я понимаю, что тебе важно. Но отчёт я не подпишу.",
}
MODEL = "primary/test-model"
ROUND = ManipulationRound(**ROUND_PAYLOAD, model_name=MODEL)
ROUND_DATA = {**ROUND_PAYLOAD, "model_name": MODEL}

REVIEW = ManipulationReview(
    boundaries_kept=True,
    reply="Ты удержал границы <b>и</b> не сорвался в a < b.",
    example_reply="Мне это не подходит.",
    model_name=MODEL,
)

# Функции хендлера, которые подменяются в сценариях.
GENERATE = "games.manipulation.handler.generate_manipulation_round"
EVALUATE = "games.manipulation.handler.evaluate_manipulation_reply"
# Творческое слово и запрет повторов живут в модуле ai.py.
PICK_SEED = "games.manipulation.ai.pick_seed_word"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``F.data``, ``ManipulationCallback`` и FSM в бою."""
    return manipulation_router


def test_manipulation_inner_screens_return_to_game() -> None:
    """Правила, раунд и шаг ответа возвращают в меню игры, а не в главное."""
    assert callbacks_of(manipulation_round_kb()) == {
        ManipulationButton.BACK.cb,
        ManipulationButton.START.cb,
    }
    assert callbacks_of(manipulation_replying_kb()) == {
        ManipulationButton.EXAMPLE.cb,
        ManipulationButton.BACK.cb,
    }
    assert "menu:main" not in callbacks_of(manipulation_round_kb())


def test_manipulation_answers_keyboard_numbers() -> None:
    """Клавиатура приёма: номер на каждый вариант плюс ряд навигации."""
    markup = manipulation_answers_kb(ROUND.options)
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    numbers = {ManipulationCallback(choice=index).pack() for index in range(4)}
    nav = [ManipulationButton.BACK.text, ManipulationButton.START.text]
    assert callbacks_of(markup) == numbers | {
        ManipulationButton.BACK.cb,
        ManipulationButton.START.cb,
    }
    assert rows == [["1", "2", "3", "4"], nav]


@pytest.mark.parametrize(
    ("choice", "header", "fragment"),
    [
        (1, "Верно", "распознал приём"),
        (3, "Не совсем", "Эмоциональный шантаж"),
    ],
)
async def test_choice_switches_to_replying(
    choice: int,
    header: str,
    fragment: str,
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Шаг 1: верный и неверный номер ведут в ожидание ответа (replying)."""
    state = fsm_context({ROUND_KEY: ROUND_DATA})

    pressed = await event_router.callback(
        router, ManipulationCallback(choice=choice).pack(), state
    )

    assert await state.get_state() == ManipulationStates.replying.state
    text = pressed.message.answers[-1]
    assert header in text
    assert fragment in text
    assert ROUND_DATA["explanation"] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        manipulation_replying_kb()
    )


async def test_choice_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Без раунда в FSM состояние не меняется, игрок получает подсказку."""
    pressed = await event_router.callback(
        router, ManipulationCallback(choice=0).pack(), fsm_state
    )

    assert await fsm_state.get_state() is None
    assert "устарел" in pressed.message.answers[-1]


async def test_choice_rejects_stale_index(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Номер вне списка вариантов не переводит в ожидание ответа."""
    state = fsm_context({ROUND_KEY: ROUND_DATA})

    pressed = await event_router.callback(
        router, ManipulationCallback(choice=7).pack(), state
    )

    assert await state.get_state() is None
    assert "Такого варианта нет" in pressed.message.answers[-1]


async def test_reply_gets_review(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Шаг 2: ответ оценивается, разбор экранирован и подписан моделью."""
    state = fsm_context({ROUND_KEY: ROUND_DATA}, ManipulationStates.replying)
    evaluate = stub.async_function(EVALUATE, result=REVIEW)

    message = await event_router.message(router, "Мне это не подходит.", state)

    assert evaluate.await_args is not None
    kwargs = evaluate.await_args.kwargs
    assert kwargs["technique"] == ROUND_DATA["options"][1]
    assert kwargs["user_reply"] == "Мне это не подходит."
    assert await state.get_state() is None
    text = message.answers[-1]
    assert "Границы удержаны" in text
    # HTML из ответа модели экранирован, а `<` в тексте не ломает разметку.
    assert "&lt;b&gt;" in text and "a &lt; b" in text
    assert f"🤖 <code>{MODEL}</code>" in text
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(
        manipulation_round_kb()
    )


async def test_reply_without_round_resets_state(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Ответ без раунда в FSM снимает состояние и просит начать заново."""
    state = fsm_context({}, ManipulationStates.replying)
    evaluate = stub.async_function(EVALUATE, result=REVIEW)

    message = await event_router.message(router, "ответ", state)

    evaluate.assert_not_awaited()
    assert await state.get_state() is None
    assert "устарел" in message.answers[-1]


async def test_show_example_skips_reply_step(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """«📖 Пример ответа» показывает эталон и снимает ожидание ответа."""
    state = fsm_context({ROUND_KEY: ROUND_DATA}, ManipulationStates.replying)

    pressed = await event_router.callback(router, ManipulationButton.EXAMPLE.cb, state)

    assert await state.get_state() is None
    text = pressed.message.answers[-1]
    assert ROUND_DATA["healthy_reply"] in text
    assert f"🤖 <code>{MODEL}</code>" in text


async def test_rule_manipulation_describes_both_steps(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Правила описывают оба шага и кнопку пропуска из Enum."""
    pressed = await event_router.callback(
        router, ManipulationButton.RULES.cb, fsm_state
    )

    rules = pressed.message.edits[-1]
    assert "Правила игры «Детектор манипуляций»" in rules
    assert ManipulationButton.EXAMPLE.text in rules
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(
        manipulation_round_kb()
    )


@pytest.mark.parametrize(
    ("exclude_scenarios", "expected_history"),
    [
        (None, [ROUND_PAYLOAD["quote"]]),
        (["старая реплика"], ["старая реплика", ROUND_PAYLOAD["quote"]]),
    ],
)
async def test_start_round_passes_and_extends_history(
    exclude_scenarios: list[str] | None,
    expected_history: list[str],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Старт передаёт историю в генератор и пополняет её новой репликой."""
    initial = {} if exclude_scenarios is None else {HISTORY_KEY: exclude_scenarios}
    state = fsm_context(initial)
    generate = stub.async_function(GENERATE, result=ROUND)

    pressed = await event_router.callback(router, ManipulationButton.START.cb, state)

    assert generate.await_args is not None
    expected_exclude = exclude_scenarios or []
    assert generate.await_args.kwargs["exclude_scenarios"] == expected_exclude
    data = await state.get_data()
    assert data[HISTORY_KEY] == expected_history
    assert data[ROUND_KEY]["quote"] == ROUND_PAYLOAD["quote"]
    text = pressed.message.answers[-1]
    assert ROUND_PAYLOAD["quote"] in text
    assert ROUND_PAYLOAD["options"][0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        manipulation_answers_kb(ROUND.options)
    )


@pytest.mark.parametrize(
    "generate",
    [
        pytest.param({"result": ROUND}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_start_round_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе, и при ошибке генерации раунда."""
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(
                router, ManipulationButton.START.cb, fsm_state, message
            )
    else:
        await event_router.callback(
            router, ManipulationButton.START.cb, fsm_state, message
        )

    assert message.deleted == 1
    data = await fsm_state.get_data()
    assert (ROUND_KEY in data) is not failed


@pytest.mark.parametrize(
    "evaluate",
    [
        pytest.param({"result": REVIEW}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_reply_removes_status_plate(
    evaluate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Плашка «⏳» разбора удаляется и при успехе, и при ошибке модели."""
    state = fsm_context({ROUND_KEY: ROUND_DATA}, ManipulationStates.replying)
    stub.async_function(EVALUATE, **evaluate)
    message = FakeMessage("Мне это не подходит.")

    if "error" in evaluate:
        with pytest.raises(RuntimeError):
            await event_router.message(router, message.text, state, fake=message)
    else:
        await event_router.message(router, message.text, state, fake=message)

    assert message.deleted == 1


async def test_generate_round_prompt_has_seed_and_exclusion(
    stub: Stubber,
    fake_ai: FakeAiInstaller,
) -> None:
    """Промпт генерации: творческое слово и строгий запрет повторов."""
    client = fake_ai([{**ROUND_PAYLOAD, "_model": MODEL}])
    stub.value(PICK_SEED, lambda: "мост")

    await generate_manipulation_round(exclude_scenarios=["старая реплика"])

    prompt = client.calls[0].user_prompt
    assert "«мост»" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert "старая реплика" in prompt
    assert client.calls[0].temperature == 0.9


async def test_generate_round_clamps_index(fake_ai: FakeAiInstaller) -> None:
    """Битый JSON уходит на второй запрос, а индекс приёма прижимается в 0..3."""
    bad = {"context": "без вариантов"}
    good = {**ROUND_PAYLOAD, "correct_index": 9, "_model": MODEL}
    client = fake_ai([bad, good])

    round_data = await generate_manipulation_round()

    assert len(client.calls) == 2
    assert round_data.correct_index == OPTIONS_COUNT - 1


async def test_evaluate_reply_parses_model(fake_ai: FakeAiInstaller) -> None:
    """Разбор ответа парсится общим ``parse_bool`` (в том числе строкой «да»)."""
    client = fake_ai(
        [
            {
                "boundaries_kept": "да",
                "reply": "Ты удержал границы.",
                "example_reply": "Мне это не подходит.",
            }
        ],
        model_name=MODEL,
    )

    review = await evaluate_manipulation_reply(
        quote=ROUND_PAYLOAD["quote"],
        technique=ROUND_PAYLOAD["options"][1],
        healthy_reply=ROUND_PAYLOAD["healthy_reply"],
        user_reply="Нет, спасибо.",
    )

    assert review.boundaries_kept is True
    assert review.example_reply == "Мне это не подходит."
    assert review.model_name == MODEL
    prompt = client.calls[0].user_prompt
    assert ROUND_PAYLOAD["quote"] in prompt
    assert ROUND_PAYLOAD["options"][1] in prompt
    assert client.calls[0].temperature == 0.3
