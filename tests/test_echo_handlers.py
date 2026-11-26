"""Тесты логики хендлера «Эха»: вердикт и подпись сработавшей модели."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram import types
from conftest import FakeMessage

from games.echo.handler import check_echo_answer
from games.echo.keyboards import EchoCallback


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет aiogram.types.Message на FakeMessage для isinstance-проверок."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_callback() -> AsyncMock:
    """Мок CallbackQuery: message — FakeMessage, answer() — AsyncMock."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    return callback


def make_state(round_data: dict[str, Any]) -> AsyncMock:
    """Мок FSMContext, возвращающий заранее записанный раунд."""
    state = AsyncMock()
    state.get_data.return_value = {"echo_round": round_data}
    return state


ROUND: dict[str, Any] = {
    "phrases": ["ф1", "ф2"],
    "options": ["механизм А", "механизм Б"],
    "correct_index": 0,
    "explanation": "разбор механизма",
}


@pytest.mark.parametrize(
    ("choice", "expected"),
    [
        (0, ("Верно", "механизм А")),
        (1, ("Не совсем", "Правильный ответ")),
    ],
)
async def test_echo_answer_verdict(choice: int, expected: tuple[str, str]) -> None:
    """Верный выбор — «Верно», неверный — раскрытие правильного варианта."""
    callback = make_callback()

    await check_echo_answer(callback, EchoCallback(choice=choice), make_state(ROUND))

    text = callback.message.answers[-1]
    assert all(fragment in text for fragment in expected)


@pytest.mark.parametrize(
    ("model_name", "with_footer"),
    [("primary/gemini-3.5-flash-lite", True), ("", False)],
)
async def test_echo_answer_model_footer(model_name: str, with_footer: bool) -> None:
    """Подпись сработавшей модели есть в разборе только при известной модели."""
    callback = make_callback()
    round_data = {**ROUND, "model_name": model_name}

    await check_echo_answer(callback, EchoCallback(choice=0), make_state(round_data))

    text = callback.message.answers[-1]
    assert ("🤖" in text) is with_footer
    if with_footer:
        assert text.endswith(f"🤖 <code>{model_name}</code>")
