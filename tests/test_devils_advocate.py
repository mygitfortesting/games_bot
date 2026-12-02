"""Тесты игры «🎭 Адвокат дьявола»: клавиатуры, ИИ-модели и FSM-сценарий."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types
from conftest import FakeMessage as BaseFakeMessage
from conftest import callbacks_of, texts_of

from common_keyboards import MainButton, MainCb, lab_menu_prov_keyboard
from games.devils_advocate.ai import (
    MAX_ROUNDS,
    DevilCounter,
    DevilVerdict,
    generate_devil_counter,
    generate_devil_verdict,
)
from games.devils_advocate.handler import (
    DevilsAdvocateStates,
    finish_debate,
    receive_reply,
    receive_thesis,
    rule_devil,
    start_devil,
    start_round,
)
from games.devils_advocate.keyboards import (
    DevilButton,
    DevilCb,
    devil_debating_kb,
    devil_finished_kb,
    devil_menu_kb,
    devil_rules_kb,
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


THESIS = "Говорить «нет» коллегам нормально."
COUNTER_PAYLOAD: dict[str, Any] = {
    "counter": "А если «нет» стоит тебе повышения?",
    "weak_point": "Скрытая цена отказа.",
}
VERDICT_PAYLOAD: dict[str, Any] = {
    "strong": "Ты держал позицию без оправданий.",
    "weak": "Во втором раунде sounded эмоция вместо опоры.",
    "strong_reply": "Мне это не подходит, и я готов к последствиям.",
}


# ---------------------------------------------------------------------------
# 1. Клавиатуры и меню раздела
# ---------------------------------------------------------------------------


def test_devils_advocate_keyboards() -> None:
    """Меню ведёт в раздел, спор — в меню игры, финал — на «Начать»."""
    assert callbacks_of(devil_menu_kb()) == {
        DevilButton.START.cb,
        DevilButton.RULES.cb,
        MainCb.MENU_PROV_LAB,
    }
    assert callbacks_of(devil_rules_kb()) == {DevilButton.BACK.cb, DevilCb.START}
    assert callbacks_of(devil_debating_kb()) == {DevilCb.FINISH, MainCb.LAB_DEVIL}
    assert callbacks_of(devil_finished_kb()) == callbacks_of(devil_rules_kb())


def test_devils_advocate_buttons_have_no_duplicate_callbacks() -> None:
    """Внутри DevilButton нет двух кнопок с одним callback_data."""
    callbacks = [button.cb for button in DevilButton]
    assert len(callbacks) == len(set(callbacks))


def test_devils_advocate_signals_do_not_clash_with_main_menu() -> None:
    """Сигналы игры не совпадают с пунктами открытия игр из MainCb."""
    assert {str(signal) for signal in DevilCb} & {
        str(signal) for signal in MainCb
    } == set()


def test_devil_button_texts() -> None:
    """Подписи кнопок процесса закреплены в Enum, а не хардкодятся."""
    assert DevilButton.START.text == "▶️ Начать"
    assert DevilButton.FINISH.text == "🏁 Завершить спор"
    assert DevilButton.BACK.text == "🔙 В начало"
    assert DevilButton.BACK.cb == MainCb.LAB_DEVIL
    assert texts_of(devil_debating_kb()) >= {
        DevilButton.FINISH.text,
        DevilButton.BACK.text,
    }


def test_lab_menu_prov_keyboard_starts_with_devil() -> None:
    """«Адвокат дьявола» первый в меню провокативных игр (сетка 2×2 ровная)."""
    markup = lab_menu_prov_keyboard()
    rows = [[button.text for button in row] for row in markup.inline_keyboard]
    assert rows[0][0] == MainButton.LAB_DEVIL.text
    assert rows[0] == [
        MainButton.LAB_DEVIL.text,
        MainButton.LAB_MANIPULATION.text,
    ]


# ---------------------------------------------------------------------------
# 2. Модели и генерация ИИ
# ---------------------------------------------------------------------------


async def test_generate_devil_counter_parses_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ LLM превращается в DevilCounter с тезисом и историей в промпте."""
    captured: dict[str, Any] = {}

    async def fake_ask(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, Any]:
        captured["user"] = user_prompt
        captured["temperature"] = temperature
        return {**COUNTER_PAYLOAD, "_model": "primary/test-model"}

    monkeypatch.setattr(
        "games.devils_advocate.ai.ask_ai_json", AsyncMock(side_effect=fake_ask)
    )

    counter = await generate_devil_counter(
        thesis=THESIS, history=["Тезис игрока: " + THESIS]
    )

    assert isinstance(counter, DevilCounter)
    assert counter.counter == COUNTER_PAYLOAD["counter"]
    assert counter.model_name == "primary/test-model"
    assert THESIS in captured["user"]
    assert captured["temperature"] == 0.9


async def test_generate_devil_counter_retries_bad_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Битый JSON уходит на второй запрос."""
    ask = AsyncMock(side_effect=[{"counter": "без слабой точки"}, {**COUNTER_PAYLOAD}])
    monkeypatch.setattr("games.devils_advocate.ai.ask_ai_json", ask)

    counter = await generate_devil_counter(thesis=THESIS, history=[])

    assert ask.await_count == 2
    assert counter.weak_point == COUNTER_PAYLOAD["weak_point"]


async def test_generate_devil_verdict_parses_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Финальный разбор парсится в DevilVerdict с тремя пунктами."""
    ask = AsyncMock(return_value={**VERDICT_PAYLOAD, "_model": "backup/a"})
    monkeypatch.setattr("games.devils_advocate.ai.ask_ai_json", ask)

    verdict = await generate_devil_verdict(thesis=THESIS, history=[])

    assert isinstance(verdict, DevilVerdict)
    assert verdict.strong == VERDICT_PAYLOAD["strong"]
    assert verdict.model_name == "backup/a"
    assert ask.await_args.kwargs["temperature"] == 0.5
    assert THESIS in ask.await_args.args[1]


async def test_start_devil_sends_welcome() -> None:
    """Вход в игру: чистый FSM, ожидание тезиса и короткое приветствие."""
    callback = make_callback()
    state = make_state(initial_data={"devil_thesis": "старый тезис"})

    await start_devil(callback, state)

    state.clear.assert_awaited_once()
    assert await state.get_state() == DevilsAdvocateStates.waiting_for_thesis.state
    text = callback.message.answers[-1]
    assert "Адвокат дьявола" in text
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        devil_menu_kb()
    )


async def test_start_round_asks_for_thesis() -> None:
    """«▶️ Начать»: чистый FSM, ожидание тезиса и короткий запрос тезиса."""
    callback = make_callback()
    state = make_state(initial_data={"devil_thesis": "старый тезис"})

    await start_round(callback, state)

    state.clear.assert_awaited_once()
    assert await state.get_state() == DevilsAdvocateStates.waiting_for_thesis.state
    assert callback.message.answers[-1] == (
        "✍️ Напиши свой тезис (убеждение или решение) в чат — и я начну атаку"
    )


async def test_rules_keep_waiting_for_thesis() -> None:
    """Правила редактируют сообщение и сохраняют ожидание тезиса."""
    callback = make_callback()
    state = make_state()

    await rule_devil(callback, state)

    assert await state.get_state() == DevilsAdvocateStates.waiting_for_thesis.state
    text = callback.message.edits[-1]
    assert "Правила" in text
    assert "случайный" not in text
    assert callbacks_of(callback.message.markups[-1]) == callbacks_of(devil_rules_kb())


# ---------------------------------------------------------------------------
# 3. FSM-сценарий: старт, три раунда, финал
# ---------------------------------------------------------------------------


async def test_receive_thesis_starts_debate() -> None:
    """Текст игрока в waiting_for_thesis тоже запускает раунд 1."""
    message = make_message(THESIS)
    state = make_state(initial_state=DevilsAdvocateStates.waiting_for_thesis.state)

    with patch(
        "games.devils_advocate.handler.generate_devil_counter",
        new_callable=AsyncMock,
        return_value=DevilCounter(**COUNTER_PAYLOAD, model_name="primary/m"),
    ) as mock_counter:
        await receive_thesis(message, state)

    mock_counter.assert_awaited_once()
    data = await state.get_data()
    assert data["devil_thesis"] == THESIS
    assert await state.get_state() == DevilsAdvocateStates.debating.state


async def test_receive_reply_runs_three_rounds_then_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Три ответа игрока: раунды 2, 3 и финальный разбор после третьего."""
    with (
        patch(
            "games.devils_advocate.handler.generate_devil_counter",
            new_callable=AsyncMock,
            return_value=DevilCounter(**COUNTER_PAYLOAD, model_name="primary/m"),
        ) as mock_counter,
        patch(
            "games.devils_advocate.handler.generate_devil_verdict",
            new_callable=AsyncMock,
            return_value=DevilVerdict(**VERDICT_PAYLOAD, model_name="primary/m"),
        ) as mock_verdict,
    ):
        state = make_state(
            initial_data={
                "devil_thesis": THESIS,
                "devil_round_number": 1,
                "devil_history": [f"Тезис игрока: {THESIS}", "Адвокат: ход 1"],
            },
            initial_state=DevilsAdvocateStates.debating.state,
        )

        await receive_reply(make_message("Ответ 1"), state)
        assert (await state.get_data())["devil_round_number"] == 2
        assert await state.get_state() == DevilsAdvocateStates.debating.state
        final_message = make_message("Ответ 2")
        await receive_reply(final_message, state)
        assert (await state.get_data())["devil_round_number"] == 3

        final_message = make_message("Ответ 3")
        await receive_reply(final_message, state)
        assert await state.get_state() is None
        assert mock_counter.await_count == 2
        mock_verdict.assert_awaited_once()

    # Текст финального разбора уходит последним сообщением спора.
    assert callbacks_of(final_message.answer_markups[-1]) == callbacks_of(
        devil_finished_kb()
    )

    verdict_args = mock_verdict.await_args.kwargs
    assert verdict_args["thesis"] == THESIS
    # История содержит и тезис, и все три ответа игрока.
    joined = "\n".join(verdict_args["history"])
    assert "Ответ 3" in joined and THESIS in joined
    data = await state.get_data()
    assert data["devil_history"][-1] == "Игрок: Ответ 3"


async def test_finish_debate_early_verdict() -> None:
    """«🏁 Завершить спор» даёт финальный разбор до третьего раунда."""
    callback = make_callback()
    state = make_state(
        initial_data={
            "devil_thesis": THESIS,
            "devil_round_number": 2,
            "devil_history": [f"Тезис игрока: {THESIS}", "Адвокат: ход"],
        },
        initial_state=DevilsAdvocateStates.debating.state,
    )

    with patch(
        "games.devils_advocate.handler.generate_devil_verdict",
        new_callable=AsyncMock,
        return_value=DevilVerdict(**VERDICT_PAYLOAD, model_name="primary/m"),
    ) as mock_verdict:
        await finish_debate(callback, state)

    mock_verdict.assert_awaited_once()
    assert await state.get_state() is None
    text = callback.message.answers[-1]
    assert "Спор окончен" in text
    assert VERDICT_PAYLOAD["strong_reply"] in text
    assert "primary/m" in text
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        devil_finished_kb()
    )
    data = await state.get_data()
    assert data["devil_round_number"] == MAX_ROUNDS


async def test_finish_debate_without_thesis() -> None:
    """Без тезиса в FSM досрочное завершение просит начать заново."""
    callback = make_callback()
    state = make_state()

    await finish_debate(callback, state)

    assert await state.get_state() is None
    assert "устарел" in callback.message.answers[-1]
    assert callbacks_of(callback.message.answer_markups[-1]) == callbacks_of(
        devil_menu_kb()
    )


async def test_receive_reply_without_thesis_resets_state() -> None:
    """Ответ в пустом FSM снимает состояние и предлагает начать заново."""
    message = make_message("Ответ")
    state = make_state(initial_state=DevilsAdvocateStates.debating.state)

    await receive_reply(message, state)

    assert await state.get_state() is None
    assert "устарел" in message.answers[-1]
