"""Общие хелперы хендлеров игр.

Здесь живут статусная плашка, история раундов, HTML-экранирование текста LLM,
проверка владельца бота и карточка копилки IT-игр (``#qa_база`` / ``#sql_база``).
"""

import contextlib
import html
import os
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from aiogram import types
from aiogram.exceptions import TelegramBadRequest

# Сколько последних раундов держим в истории: их игры не повторяют.
HISTORY_LIMIT = 15

# Отказ, если не задан канал для сохранения карточек копилки.
NO_SAVE_CHAT_TEXT = (
    "Не задан QA_SAVE_CHAT_ID или LOG_CHAT_ID — сохранять карточки некуда"
)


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


def is_admin(user_id: int | None) -> bool:
    """Правда ли, что действие выполняет владелец бота (``ADMIN_ID``)."""
    admin_id = os.getenv("ADMIN_ID", "").strip()
    return bool(admin_id) and user_id is not None and str(user_id) == admin_id


def save_chat_id() -> str:
    """ID канала для копилки: отдельный ``QA_SAVE_CHAT_ID`` или ``LOG_CHAT_ID``."""
    return (os.getenv("QA_SAVE_CHAT_ID") or os.getenv("LOG_CHAT_ID") or "").strip()


def numbered_topics_text(
    title: str,
    titles: Sequence[str],
    *,
    escape: Callable[[str], str] = html.escape,
) -> str:
    """Заголовок и нумерованный список тем для экрана выбора темы.

    ``escape`` по умолчанию — обычное HTML-экранирование; IT-игры передают
    :func:`safe_html_with_code`, чтобы ``<code>`` в заголовке конспекта остался
    моноширинным, а одиночные ``<`` / ``>`` не ломали разметку.
    """
    lines = [f"{index}. {escape(item)}" for index, item in enumerate(titles, start=1)]
    return f"{title}\n\n" + "\n".join(lines)


def save_card_body(tag: str, lines: Sequence[str], last_review: str = "") -> str:
    """HTML-карточка копилки: тег ``#*_база``, строки раунда и разбор ответа ИИ.

    Каждая строка уже собрана игрой через :func:`safe_html_with_code`: текст
    LLM с ``<`` / ``>`` (SQL-условия, листинги) не должен ломать разметку.
    """
    card = "\n".join((tag, *lines))
    if last_review:
        review = safe_html_with_code(last_review)
        card += f"\n\n💡 <b>Разбор ответа ИИ:</b>\n{review}"
    return card
