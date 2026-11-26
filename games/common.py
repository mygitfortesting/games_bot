"""Общие хелперы хендлеров игр: статусная плашка, история и HTML-экранирование."""

import contextlib
import html
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import types
from aiogram.exceptions import TelegramBadRequest

# Сколько последних раундов держим в истории: их игры не повторяют.
HISTORY_LIMIT = 15


async def run_with_status[RoundT](
    status_message: types.Message,
    generate: Callable[[], Awaitable[RoundT]],
) -> RoundT:
    """Генерирует раунд и гарантированно убирает статусную плашку «⏳».

    Плашка удаляется в ``finally``, поэтому не остаётся висеть даже тогда,
    когда нейросеть вернула ошибку и хендлер упал.
    """
    try:
        return await generate()
    finally:
        # Сообщение могло устареть или уже быть удалённым — это не наш сбой.
        with contextlib.suppress(TelegramBadRequest):
            await status_message.delete()


def load_history(state_data: dict[str, Any], key: str) -> list[str]:
    """Возвращает сохранённую историю раундов из данных FSM.

    История живёт в FSM между раундами: новый старт её читает, но не затирает.
    """
    return list(state_data.get(key) or [])


def append_history(history: list[str], item: str) -> list[str]:
    """Добавляет раунд в историю и обрезает её до ``HISTORY_LIMIT``."""
    return [*history, item][-HISTORY_LIMIT:]


def safe_html_with_code(text: str) -> str:
    """Безопасный HTML из текста LLM с сохранением парных тегов ``<code>``.

    Текст от модели отправляется с ``parse_mode="HTML"``, но в SQL-условиях
    встречаются ``<`` и ``>`` (``age > 18``, ``id <> 0``), а непарный символ
    роняет отправку в ``TelegramBadRequest: can't parse entities``. Поэтому
    экранируем весь текст через ``html.escape``, а затем возвращаем парные
    ``&lt;code&gt;`` / ``&lt;/code&gt;`` обратно в настоящие теги — так код остаётся
    моноширинным.
    """
    escaped = html.escape(text)
    # Восстанавливаем только ПАРНЫЕ теги: одиночный <code> оставляем экранированным,
    # иначе Telegram получит незакрытый тег и упадёт с «can't parse entities».
    if escaped.count("&lt;code&gt;") == escaped.count("&lt;/code&gt;"):
        escaped = escaped.replace("&lt;code&gt;", "<code>").replace(
            "&lt;/code&gt;", "</code>"
        )
    return escaped
