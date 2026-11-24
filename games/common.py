"""Общие хелперы хендлеров игр: статусная плашка и история раундов в FSM."""

import contextlib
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
