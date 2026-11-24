"""Тесты логики хендлеров «Эха»: правильный и неправильный ответ игрока."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram import types

from games.echo.handler import check_echo_answer
from games.echo.keyboards import EchoCallback

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет aiogram.types.Message на FakeMessage для isinstance-проверок."""
    monkeypatch.setattr(types, "Message", FakeMessage)


class FakeMessage:
    """Фейковый Message: запоминает отправленные ответы.

    В тестах подменяем aiogram.types.Message на этот класс (monkeypatch),
    чтобы isinstance-проверки внутри хендлеров проходили без сети и Telegram.
    """

    def __init__(self) -> None:
        self.answers: list[str] = []

    async def answer(self, text: str, **kwargs) -> None:
        """Фиксирует текст ответа бота для последующих проверок."""
        self.answers.append(text)


def make_callback() -> AsyncMock:
    """Мок CallbackQuery: message — FakeMessage, answer() — AsyncMock."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    return callback


def make_state(round_data: dict) -> AsyncMock:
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


async def test_correct_answer() -> None:
    """Верный выбор: бот отвечает «Верно» и показывает правильный вариант."""
    callback = make_callback()
    callback_data = EchoCallback(choice=0)
    await check_echo_answer(callback, callback_data, make_state(ROUND))
    text = callback.message.answers[0]
    assert "Верно" in text
    assert "механизм А" in text


async def test_wrong_answer() -> None:
    """Неверный выбор: бот отвечает «Не совсем» и раскрывает верный ответ."""
    callback = make_callback()
    callback_data = EchoCallback(choice=1)
    await check_echo_answer(callback, callback_data, make_state(ROUND))
    text = callback.message.answers[0]
    assert "Не совсем" in text
    assert "Правильный ответ" in text


async def test_answer_shows_model_name() -> None:
    """В разборе есть подпись сработавшей модели, если она известна."""
    callback = make_callback()
    callback_data = EchoCallback(choice=0)
    round_with_model = {**ROUND, "model_name": "primary/gemini-3.5-flash-lite"}
    await check_echo_answer(callback, callback_data, make_state(round_with_model))
    text = callback.message.answers[0]
    assert text.endswith("🤖 <code>primary/gemini-3.5-flash-lite</code>")


async def test_answer_omits_model_name_when_unknown() -> None:
    """Без известной модели никакой подписи в конце разбора нет."""
    callback = make_callback()
    callback_data = EchoCallback(choice=0)
    await check_echo_answer(callback, callback_data, make_state(ROUND))
    assert "🤖" not in callback.message.answers[0]
