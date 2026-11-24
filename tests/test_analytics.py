"""Тесты тихой ленты событий: тихий режим, описание действий и устойчивость."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Update

from common_keyboards import MainCb
from services.analytics import CALLBACK_TITLES, TelegramLogMiddleware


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
    result = await middleware(
        handler, make_callback_update(MainCb.LAB_ECHO), {"bot": bot}
    )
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

    result = await middleware(
        handler, make_callback_update(MainCb.LAB_COURAGE), {"bot": bot}
    )
    await _drain(middleware)

    assert result == "handled"
    handler.assert_awaited_once()
    bot.send_message.assert_awaited_once()
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100500"
    assert kwargs["disable_notification"] is True
    text: str = kwargs["text"]
    assert "🥷 Тренажёр смелости" in text
    assert "id 42" in text


async def test_menu_transitions_are_not_logged() -> None:
    """Переходы по меню (menu:main, menu:lab, menu:logic) в ленту не попадают."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()

    for cb in (MainCb.MENU_MAIN, MainCb.MENU_PROV_LAB, MainCb.MENU_LOGIC_LAB):
        await middleware(AsyncMock(), make_callback_update(cb), {"bot": bot})
    await _drain(middleware)

    bot.send_message.assert_not_awaited()
    bot.edit_message_text.assert_not_awaited()


async def test_unknown_callback_data_is_logged_as_is() -> None:
    """Неизвестные внутренние шаги логируются исходным callback_data."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()

    await middleware(AsyncMock(), make_callback_update("fort:unknown"), {"bot": bot})
    await _drain(middleware)

    text: str = bot.send_message.await_args.kwargs["text"]
    assert "fort:unknown" in text


def test_callback_titles_collect_all_game_buttons() -> None:
    """Словарь названий собран из Enum всех игр и главного меню."""
    assert CALLBACK_TITLES[MainCb.LAB_ECHO] == "🪞 Эхо-механизм"
    assert CALLBACK_TITLES["lab:echo-start"] in {
        "Сгенерировать высказывания",
        "➡️ Следующий кейс",
    }
    assert CALLBACK_TITLES["riddle:give-up"] == "🏳️ Я сдаюсь!"
    assert CALLBACK_TITLES["fort:start"] == "🗝 Войти в башню"


async def test_parametrized_callbacks_are_logged_with_titles() -> None:
    """Параметризованные колбэки получают человекочитаемые подписи."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()

    callbacks = [
        "truth_topic:cinema",
        "truth_ans:True",
        "echo:1",
    ]
    for cb in callbacks:
        await middleware(AsyncMock(), make_callback_update(cb), {"bot": bot})
    await _drain(middleware)

    texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert "🎯 Выбор темы в Правде или лжи" in texts[0]
    assert "✅❌ Ответ в Правде или лжи: ✅ Правда" in texts[1]
    assert "🪞 Выбор паттерна в Эхо: вариант 2" in texts[2]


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


async def test_stats_message_is_updated_on_start_and_game() -> None:
    """При STATS_MSG_ID дашборд правится на /start и запуске игры."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500", stats_msg_id=777)
    assert middleware.stats_msg_id == "777"
    bot = make_bot()
    bot.edit_message_text = AsyncMock(return_value=None)

    await middleware(AsyncMock(), make_update("/start", user_id=1), {"bot": bot})
    await middleware(
        AsyncMock(), make_callback_update(MainCb.LAB_ECHO, user_id=1), {"bot": bot}
    )
    await middleware(
        AsyncMock(), make_callback_update(MainCb.LAB_ECHO, user_id=2), {"bot": bot}
    )
    # Обычные игровые действия дашборд не трогают.
    await middleware(
        AsyncMock(), make_callback_update("lab:echo-rules", user_id=3), {"bot": bot}
    )
    await _drain(middleware)

    assert bot.edit_message_text.await_count == 3
    kwargs = bot.edit_message_text.await_args_list[-1].kwargs
    assert kwargs["chat_id"] == "-100500"
    assert kwargs["message_id"] == 777
    assert "Уникальных пользователей: 2" in kwargs["text"]
    assert "🪞 Эхо: 2" in kwargs["text"]


async def test_stats_counters_without_stats_message() -> None:
    """Без STATS_MSG_ID счётчики ведутся, но сообщение не правится."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    bot = make_bot()
    bot.edit_message_text = AsyncMock(return_value=None)

    await middleware(
        AsyncMock(), make_callback_update(MainCb.MENU_RIDDLE, user_id=5), {"bot": bot}
    )
    await _drain(middleware)

    bot.edit_message_text.assert_not_awaited()
    assert middleware._users == {5}
    assert middleware._launches == {"🕵️ Детективная логика": 1}


async def test_stats_edit_error_is_swallowed() -> None:
    """Ошибка правки дашборда не мешает хендлеру и ленте событий."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500", stats_msg_id=777)
    bot = make_bot()
    bot.edit_message_text = AsyncMock(side_effect=RuntimeError("сообщение удалено"))

    result = await middleware(AsyncMock(return_value="ok"), make_update(), {"bot": bot})
    await _drain(middleware)

    assert result == "ok"
    bot.send_message.assert_awaited_once()


async def test_missing_bot_does_not_break_handler() -> None:
    """Без объекта bot в data middleware просто пропускает логирование."""
    middleware = TelegramLogMiddleware(log_chat_id="-100500")
    handler = AsyncMock(return_value="ok")

    result: Any = await middleware(handler, make_update("/help"), {})

    assert result == "ok"
    handler.assert_awaited_once()
    assert middleware._tasks == set()
