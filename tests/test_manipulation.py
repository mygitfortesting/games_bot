"""Тесты игры «🧊 Детектор манипуляций»: клавиатуры, модели, двухшаговый FSM."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types
from conftest import FakeMessage as BaseFakeMessage
from conftest import callbacks_of, texts_of

from common_keyboards import (
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    lab_menu_prov_keyboard,
)
from games.manipulation.ai import (
    OPTIONS_COUNT,
    ManipulationReview,
    ManipulationRound,
    evaluate_manipulation_reply,
    generate_manipulation_round,
)
from games.manipulation.handler import (
    ManipulationStates,
    _review_text,
    check_manipulation_choice,
    process_manipulation_reply,
    rule_manipulation,
    show_example,
    start_manipulation,
)
from games.manipulation.keyboards import (
    ManipulationButton,
    ManipulationCallback,
    ManipulationCb,
    manipulation_answers_kb,
    manipulation_menu_kb,
    manipulation_replying_kb,
    manipulation_round_kb,
)

# ---------------------------------------------------------------------------
# Моки и фикстуры
# ---------------------------------------------------------------------------


class FakeMessage(BaseFakeMessage):
    """Общий FakeMessage: ответ-превью — этот же объект."""

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        await super().answer(text, reply_markup, **kwargs)
        return self

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        await super().edit_text(text, reply_markup, **kwargs)
        return self


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет ``types.Message`` на FakeMessage для isinstance-проверок."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_callback() -> AsyncMock:
    """Мок нажатия кнопки игры с фейковым сообщением."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    return callback


def make_message(text: str = "") -> FakeMessage:
    """Фейковое входящее сообщение с текстом игрока."""
    message = FakeMessage()
    message.text = text  # type: ignore[attr-defined]
    return message


def make_state(
    initial_data: dict[str, Any] | None = None,
    initial_state: str | None = None,
) -> AsyncMock:
    """Мок FSMContext с реальным сохранением данных и состояния."""
    state = AsyncMock()
    stored = dict(initial_data or {})
    current = initial_state

    async def get_data() -> dict[str, Any]:
        return stored

    async def update_data(values: dict[str, Any] | None = None, **kwargs: Any) -> None:
        stored.update(values or {})
        stored.update(kwargs)

    async def get_state() -> str | None:
        return current

    async def set_state(value: Any) -> None:
        nonlocal current
        current = value.state if hasattr(value, "state") else value

    state.get_data.side_effect = get_data
    state.update_data.side_effect = update_data
    state.get_state.side_effect = get_state
    state.set_state.side_effect = set_state
    return state


# Данные раунда в FSM: правильный приём под индексом 1.
ROUND: dict[str, Any] = {
    "context": "Коллега просит прикрыть его отчёт.",
    "quote": "Ну ты же не хочешь, чтобы меня уволили?",
    "options": ["Обесценивание", "Эмоциональный шантаж", "Газлайтинг", "Долг"],
    "correct_index": 1,
    "explanation": "Давление на страх потери и чувство долга.",
    "healthy_reply": "Я понимаю, что тебе важно. Но отчёт я не подпишу.",
    "model_name": "primary/test-model",
}

ROUND_MODEL = ManipulationRound(**ROUND)

# JSON-ответ модели на генерацию раунда.
ROUND_PAYLOAD: dict[str, Any] = {
    "context": ROUND["context"],
    "quote": ROUND["quote"],
    "options": ROUND["options"],
    "correct_index": 1,
    "explanation": ROUND["explanation"],
    "healthy_reply": ROUND["healthy_reply"],
}


# ---------------------------------------------------------------------------
# 1. Клавиатуры и меню раздела
# ---------------------------------------------------------------------------


def test_manipulation_keyboards() -> None:
    """Меню игры ведёт в раздел, внутренние окна — в меню самой игры."""
    assert callbacks_of(manipulation_menu_kb()) == {
        ManipulationButton.START.cb,
        ManipulationButton.RULES.cb,
        MainCb.MENU_PROV_LAB,
    }
    assert callbacks_of(manipulation_round_kb()) == {
        ManipulationCb.START,
        MainCb.LAB_MANIPULATION,
    }
    assert callbacks_of(manipulation_replying_kb()) == {
        ManipulationCb.EXAMPLE,
        MainCb.LAB_MANIPULATION,
    }
    round_markup = manipulation_round_kb()
    # Внутренние окна возвращают в меню игры, а не в главное меню.
    assert MainCb.MENU_MAIN not in callbacks_of(round_markup)


def test_manipulation_rules_button_uses_shared_text() -> None:
    """Кнопка правил — общая подпись RULES_BUTTON_TEXT и свой сигнал."""
    assert ManipulationButton.RULES.text == RULES_BUTTON_TEXT
    assert ManipulationButton.RULES.cb == ManipulationCb.RULES
    assert RULES_BUTTON_TEXT in texts_of(manipulation_menu_kb())


def test_manipulation_buttons_have_no_duplicate_callbacks() -> None:
    """Внутри ManipulationButton нет двух кнопок с одним callback_data."""
    callbacks = [button.cb for button in ManipulationButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(ManipulationButton, "NEXT")


def test_manipulation_signals_do_not_clash_with_main_menu() -> None:
    """Сигналы игры не совпадают с пунктами открытия игр из MainCb."""
    assert {str(signal) for signal in ManipulationCb} & {
        str(signal) for signal in MainCb
    } == set()


def test_manipulation_answers_keyboard_numbers() -> None:
    """Клавиатура приёма: номер на каждый вариант + ряд навигации."""
    options = ROUND["options"]
    markup = manipulation_answers_kb(options)
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    numbers = {ManipulationCallback(choice=index).pack() for index in range(4)}
    assert callbacks_of(markup) == numbers | {
        MainCb.LAB_MANIPULATION,
        ManipulationCb.START,
    }
    nav_row = [ManipulationButton.BACK.text, ManipulationButton.START.text]
    assert rows == [["1", "2", "3", "4"], nav_row]


def test_lab_menu_prov_keyboard_is_alphabetical() -> None:
    """Раздел провокативных игр: игры по алфавиту названий, по две в ряд."""
    markup = lab_menu_prov_keyboard()
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    assert rows == [
        [MainButton.LAB_DEVIL.text, MainButton.LAB_MANIPULATION.text],
        [MainButton.LAB_COURAGE.text, MainButton.LAB_ECHO.text],
        [MainButton.BACK_TO_MAIN.text],
    ]
    names = [text.split(" ", 1)[1] for text in rows[0] + rows[1]]
    assert names == sorted(names)
    assert callbacks_of(markup) == {
        MainCb.LAB_DEVIL,
        MainCb.LAB_MANIPULATION,
        MainCb.LAB_COURAGE,
        MainCb.LAB_ECHO,
        MainCb.MENU_MAIN,
    }


# ---------------------------------------------------------------------------
# 2. Модели и генерация
# ---------------------------------------------------------------------------


async def test_generate_manipulation_round_builds_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ LLM превращается в ManipulationRound с четырьмя вариантами."""
    captured: dict[str, Any] = {}

    async def fake_ask(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, Any]:
        captured["user"] = user_prompt
        captured["temperature"] = temperature
        return {**ROUND_PAYLOAD, "_model": "primary/test-model"}

    monkeypatch.setattr(
        "games.manipulation.ai.ask_ai_json", AsyncMock(side_effect=fake_ask)
    )
    monkeypatch.setattr("games.manipulation.ai.pick_seed_word", lambda: "мост")

    round_data = await generate_manipulation_round(exclude_scenarios=["старая реплика"])

    assert isinstance(round_data, ManipulationRound)
    assert round_data.quote == ROUND["quote"]
    assert len(round_data.options) == OPTIONS_COUNT
    assert round_data.correct_index == 1
    assert round_data.model_name == "primary/test-model"
    assert "«мост»" in captured["user"]
    assert "СТРОГИЙ ЗАПРЕТ" in captured["user"]
    assert captured["temperature"] == 0.9


async def test_generate_manipulation_round_retries_and_clamps_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Битый JSON уходит на второй запрос, а индекс приёма прижимается в 0..3."""
    bad = {"context": "без вариантов"}
    good = {**ROUND_PAYLOAD, "correct_index": 9}
    ask = AsyncMock(side_effect=[bad, good])
    monkeypatch.setattr("games.manipulation.ai.ask_ai_json", ask)

    round_data = await generate_manipulation_round()

    assert ask.await_count == 2
    assert round_data.correct_index == OPTIONS_COUNT - 1


async def test_evaluate_manipulation_reply_parses_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Разбор ответа парсится общим parse_bool (в том числе строкой «да»)."""
    ask = AsyncMock(
        return_value={
            "boundaries_kept": "да",
            "reply": "Ты удержал границы.",
            "example_reply": "Мне это не подходит.",
            "_model": "primary/test-model",
        }
    )
    monkeypatch.setattr("games.manipulation.ai.ask_ai_json", ask)

    review = await evaluate_manipulation_reply(
        quote=ROUND["quote"],
        technique=ROUND["options"][1],
        healthy_reply=ROUND["healthy_reply"],
        user_reply="Нет, спасибо.",
    )

    assert isinstance(review, ManipulationReview)
    assert review.boundaries_kept is True
    assert review.example_reply == "Мне это не подходит."
    assert review.model_name == "primary/test-model"
    assert ask.await_args.kwargs["temperature"] == 0.3
    user_prompt = ask.await_args.args[1]
    assert ROUND["quote"] in user_prompt
    assert ROUND["options"][1] in user_prompt


# ---------------------------------------------------------------------------
# 3. Двухшаговый сценарий FSM
# ---------------------------------------------------------------------------


async def test_start_manipulation_shows_round_and_passes_history() -> None:
    """Старт: раунд в FSM, история пополняется, текст и клавиатура уходят игроку."""
    callback = make_callback()
    state = make_state(initial_data={"manipulation_history": ["старая"]})

    with patch(
        "games.manipulation.handler.generate_manipulation_round",
        new_callable=AsyncMock,
        return_value=ROUND_MODEL,
    ) as mock_gen:
        await start_manipulation(callback, state)

    assert mock_gen.await_args.kwargs["exclude_scenarios"] == ["старая"]
    data = await state.get_data()
    assert data["manipulation_round"]["quote"] == ROUND["quote"]
    assert data["manipulation_history"] == ["старая", ROUND["quote"]]
    assert await state.get_state() is None
    text = callback.message.answers[-1]
    assert ROUND["quote"] in text and ROUND["options"][0] in text
    assert "primary/test-model" in text
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        manipulation_answers_kb(ROUND["options"])
    )


async def test_check_manipulation_choice_wrong_switches_to_replying() -> None:
    """Шаг 1: неверный номер объясняет верный приём и ждёт ответ в FSM."""
    callback = make_callback()
    state = make_state(initial_data={"manipulation_round": ROUND})

    await check_manipulation_choice(callback, ManipulationCallback(choice=3), state)

    assert await state.get_state() == ManipulationStates.replying.state
    text = callback.message.answers[-1]
    assert "Не совсем" in text
    assert ROUND["options"][1] in text
    assert ROUND["explanation"] in text
    assert ManipulationButton.EXAMPLE.text in text
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        manipulation_replying_kb()
    )


async def test_check_manipulation_choice_correct() -> None:
    """Шаг 1: верный номер даёт подтверждение и тоже ведёт в replying."""
    callback = make_callback()
    state = make_state(initial_data={"manipulation_round": ROUND})

    await check_manipulation_choice(callback, ManipulationCallback(choice=1), state)

    assert await state.get_state() == ManipulationStates.replying.state
    assert "Верно" in callback.message.answers[-1]


async def test_check_manipulation_choice_expired_round() -> None:
    """Без раунда в FSM состояние не меняется, игрок получает подсказку."""
    callback = make_callback()
    state = make_state()

    await check_manipulation_choice(callback, ManipulationCallback(choice=0), state)

    assert await state.get_state() is None
    assert "устарел" in callback.message.answers[-1]


async def test_check_manipulation_choice_rejects_stale_index() -> None:
    """Номер вне списка вариантов не переводит в ожидание ответа."""
    callback = make_callback()
    state = make_state(initial_data={"manipulation_round": ROUND})

    await check_manipulation_choice(callback, ManipulationCallback(choice=7), state)

    assert await state.get_state() is None
    assert "Такого варианта нет" in callback.message.answers[-1]


async def test_process_manipulation_reply_shows_review() -> None:
    """Шаг 2: ответ игрока оценивается, разбор экранирован и подписан моделью."""
    message = make_message("Мне это не подходит.")
    state = make_state(
        initial_data={"manipulation_round": ROUND},
        initial_state=ManipulationStates.replying.state,
    )
    review = ManipulationReview(
        boundaries_kept=True,
        reply="Ты не провалился в оправдания <b>и</b> удержал a < b.",
        example_reply="Я понимаю, но нет.",
        model_name="primary/test-model",
    )

    with patch(
        "games.manipulation.handler.evaluate_manipulation_reply",
        new_callable=AsyncMock,
        return_value=review,
    ) as mock_eval:
        await process_manipulation_reply(message, state)

    assert mock_eval.await_args.kwargs["technique"] == ROUND["options"][1]
    assert mock_eval.await_args.kwargs["user_reply"] == "Мне это не подходит."
    assert await state.get_state() is None
    text = message.answers[-1]
    assert "Границы удержаны" in text
    # HTML из ответа модели экранирован, а `<` в тексте не ломает разметку.
    assert "&lt;b&gt;" in text and "a &lt; b" in text
    assert "primary/test-model" in text
    # Экран разбора возвращает в меню игры, а не в главное меню.
    assert MainCb.LAB_MANIPULATION in callbacks_of(message.answer_markups[-1])


async def test_show_example_skips_reply_step() -> None:
    """«📖 Пример ответа» показывает эталон и снимает ожидание ответа."""
    callback = make_callback()
    state = make_state(
        initial_data={"manipulation_round": ROUND},
        initial_state=ManipulationStates.replying.state,
    )

    await show_example(callback, state)

    assert await state.get_state() is None
    text = callback.message.answers[-1]
    assert ROUND["healthy_reply"] in text
    assert "primary/test-model" in text


async def test_rule_manipulation_handler() -> None:
    """Правила описывают оба шага и кнопку пропуска из Enum."""
    callback = make_callback()

    await rule_manipulation(callback)

    assert len(callback.message.edits) == 1
    rules = callback.message.edits[0]
    assert "Правила игры «Детектор манипуляций»" in rules
    assert ManipulationButton.EXAMPLE.text in rules
    assert callbacks_of(callback.message.markups[-1]) == callbacks_of(
        manipulation_round_kb()
    )


def test_review_text_negative_keeps_footer() -> None:
    """Негативный разбор тоже содержит подпись модели и ярлык провала."""
    text = _review_text(
        ManipulationReview(
            boundaries_kept=False,
            reply="Ты начал оправдываться.",
            example_reply="Нет.",
            model_name="backup/a",
        )
    )

    assert "втянули" in text
    assert "🤖 <code>backup/a</code>" in text
