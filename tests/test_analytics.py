"""Тесты тихой ленты событий: тихий режим, описание действий и устойчивость."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Update

from services.analytics import TelegramLogMiddleware


def make_update(text: str = "/start", user_id: int = 42) -> Update:
    """Собирает минимальный валидный Update (message с текстом)."""
    return Update.model_validate(
        {
            "update_id": 100500,
            "message": {
                "message_id": 1,
                "date": 1700000000,
                "chat": {"id": user_id, "type": "private"},
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "Аня",
                    "username": "anya",
                },
                "text": text,
            },
        }
    )


def make_callback_update(cb: str, user_id: int = 42) -> Update:
    """Собирает Update с нажатием инлайн-кнопки."""
    return Update.model_validate(
        {
            "update_id": 100501,
            "callback_query": {
                "id": "cb-1",
                "chat_instance": "1",
                "data": cb,
                "from": {"id": user_id, "is_bot": False, "first_name": "Аня"},
                "message": {
                    "message_id": 2,
                    "date": 1700000000,
                    "chat": {"id": user_id, "type": "private"},
                    "text": "Меню",
                },
            },
        }
    )


def make_bot() -> AsyncMock:
    """Мок бота с асинхронным ``send_message``."""
    bot = AsyncMock()
    bot.send_message = AsyncMock(return_value=None)
    return bot


async def _drain(middleware: TelegramLogMiddleware) -> None:
    """Дожидается выполнения всех фоновых задач middleware."""
    tasks = list(middleware._tasks)
    if tasks:
        await asyncio.gather(*tasks)


async def test_silent_mode_without_log_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без LOG_CHAT_ID ничего не отправляется, а хендлер всё равно вызывается."""
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    monkeypatch.delenv("ADMIN_ID", raising=False)
    middleware = TelegramLogMiddleware()
    assert middleware.log_chat_id == ""

    handler = AsyncMock(return_value="result")
    bot = make_bot()
    result = await middleware(handler, make_update(), {"bot": bot})
    await _drain(middleware)

    assert result == "result"
    handler.assert_awaited_once()
    bot.send_message.assert_not_awaited()
    assert middleware._tasks == set()


async def test_admin_clicks_are_not_logged() -> None:
    """Клики владельца бота (ADMIN_ID) в ленту не попадают."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500", admin_id=42)
    assert middleware.log_chat_id == "-100500"
    assert middleware.admin_id == "42"

    handler = AsyncMock(return_value="handled")
    bot = make_bot()
    result = await middleware(handler, make_callback_update("menu:logic"), {"bot": bot})
    await _drain(middleware)

    assert result == "handled"
    handler.assert_awaited_once()
    bot.send_message.assert_not_awaited()
    assert middleware._tasks == set()


async def test_button_click_is_logged_with_human_title() -> None:
    """Нажатие кнопки обычным пользователем уходит красивым сообщением."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    handler = AsyncMock(return_value="handled")
    bot = make_bot()

    result = await middleware(handler, make_callback_update("menu:logic"), {"bot": bot})
    await _drain(middleware)

    assert result == "handled"
    handler.assert_awaited_once()
    bot.send_message.assert_awaited_once()
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100500"
    assert kwargs["disable_notification"] is True
    text: str = kwargs["text"]
    assert "🧩 Логические игры" in text
    assert "Аня" in text
    assert "id 42" in text


async def test_unknown_callback_data_is_logged_as_is() -> None:
    """Внутренние шаги игры логируются исходным callback_data."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()

    await middleware(AsyncMock(), make_callback_update("echo:ans:2"), {"bot": bot})
    await _drain(middleware)

    text: str = bot.send_message.await_args.kwargs["text"]
    assert "echo:ans:2" in text


async def test_command_and_text_reply_are_logged() -> None:
    """Команда и текстовый ответ игрока логируются без самого текста."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()

    await middleware(AsyncMock(), make_update("/logic"), {"bot": bot})
    await middleware(
        AsyncMock(), make_update("мой тайный ответ про клиента"), {"bot": bot}
    )
    await _drain(middleware)

    assert bot.send_message.await_count == 2
    first: str = bot.send_message.await_args_list[0].kwargs["text"]
    second: str = bot.send_message.await_args_list[1].kwargs["text"]
    assert "/logic" in first
    assert "✍️ Отправил текстовый ответ" in second
    assert "мой тайный ответ" not in second


async def test_send_error_is_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    """Ошибка send_message не мешает хендлеру вернуть результат."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    handler = AsyncMock(return_value="ok")
    bot = make_bot()
    bot.send_message = AsyncMock(side_effect=RuntimeError("Telegram недоступен"))

    with caplog.at_level("WARNING", logger="services.analytics"):
        result = await middleware(
            handler, make_update("ответ игрока", user_id=7), {"bot": bot}
        )
        await _drain(middleware)

    assert result == "ok"
    handler.assert_awaited_once()
    bot.send_message.assert_awaited_once()
    assert "Не удалось отправить событие в лог-канал" in caplog.text


async def test_missing_bot_does_not_break_handler() -> None:
    """Без объекта bot в data middleware просто пропускает логирование."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    handler = AsyncMock(return_value="ok")

    result: Any = await middleware(handler, make_update("/help"), {})

    assert result == "ok"
    handler.assert_awaited_once()
    assert middleware._tasks == set()
