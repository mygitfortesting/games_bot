"""Общие хелперы хендлеров игр.

Здесь живут статусная плашка, история раундов, HTML-экранирование текста LLM,
уровни сложности IT-тренажёров, проверка владельца бота и карточка копилки
IT-игр (``#qa_база`` / ``#sql_база`` / ``#python_база`` / ``#playwright_база`` /
``#linux_база`` / ``#git_база``).
"""

import contextlib
import html
import os
import re
from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from typing import Any

from aiogram import types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext

# Сколько последних раундов держим в истории: их игры не повторяют.
HISTORY_LIMIT = 15

# Блочные HTML-теги, которые иногда вставляет LLM: их нельзя показывать игроку
# как текст, но и отправлять в Telegram нельзя — абзацы становятся переносами.
_BR_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_CLOSE_TAG = re.compile(r"</(?:p|div)>\s*", re.IGNORECASE)
_BLOCK_OPEN_TAG = re.compile(r"<(?:p|div)>\s*", re.IGNORECASE)
_EXTRA_BLANK_LINES = re.compile(r"\n{3,}")
_BLANK_LINES = "\n\n"
# Код от LLM не трогаем: ``<p>`` / ``<br>`` внутри ``<code>`` или фенсов — часть
# листинга, а не разметка абзацев.
_CODE_SEGMENT = re.compile(
    r"(<code>.*?</code>|```.*?```)",
    re.IGNORECASE | re.DOTALL,
)

# Отказ, если не задан канал для сохранения карточек копилки.
NO_SAVE_CHAT_TEXT = (
    "Не задан QA_SAVE_CHAT_ID или LOG_CHAT_ID — сохранять карточки некуда"
)
#: Ключ FSM, в котором хранится выбранный уровень сложности IT-тренажёров.
IT_LEVEL_KEY = "it_level"


class ItLevel(StrEnum):
    """Уровень сложности IT-тренажёров (QA, SQL, Python, Playwright, Linux, Git)."""

    JUNIOR = "junior"
    MIDDLE = "middle"
    SENIOR = "senior"

    @property
    def label(self) -> str:
        """Подпись уровня для сообщений игроку: «🟡 Middle»."""
        return IT_LEVEL_LABELS[self]

    @property
    def tag(self) -> str:
        """Короткая метка уровня для тегов копилки: «Middle»."""
        return IT_LEVEL_TAGS[self]


IT_LEVEL_LABELS: dict[ItLevel, str] = {
    ItLevel.JUNIOR: "🟢 Junior",
    ItLevel.MIDDLE: "🟡 Middle",
    ItLevel.SENIOR: "🔴 Senior",
}

IT_LEVEL_TAGS: dict[ItLevel, str] = {
    ItLevel.JUNIOR: "Junior",
    ItLevel.MIDDLE: "Middle",
    ItLevel.SENIOR: "Senior",
}

IT_LEVEL_HINTS: dict[ItLevel, str] = {
    ItLevel.JUNIOR: (
        "Уровень сложности — Junior: базовый синтаксис, фундаментальные понятия "
        "и типовые сценарии без экзотических ловушек."
    ),
    ItLevel.MIDDLE: (
        "Уровень сложности — Middle: реальные рабочие кейсы, подводные камни "
        "и типичные баги продакшена."
    ),
    ItLevel.SENIOR: (
        "Уровень сложности — Senior: архитектура, производительность, "
        "оптимизация и сложные граничные случаи."
    ),
}


_DEFAULT_IT_LEVEL: ItLevel = ItLevel.MIDDLE


def get_it_level(data: dict[str, Any]) -> ItLevel:
    """Возвращает выбранный уровень из данных FSM (Middle, если не задан)."""
    try:
        return ItLevel(str(data.get(IT_LEVEL_KEY) or _DEFAULT_IT_LEVEL))
    except ValueError:
        return _DEFAULT_IT_LEVEL


async def set_it_level(state: FSMContext, level: ItLevel) -> None:
    """Сохраняет уровень сложности в FSM, не трогая остальные данные игры."""
    await state.update_data({IT_LEVEL_KEY: str(level)})


def build_level_hint(level: ItLevel) -> str:
    """Директива уровня для промптов генерации и проверки ответа."""
    return IT_LEVEL_HINTS[level]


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


def _normalize_prose(segment: str) -> str:
    """Заменяет блочные HTML-теги обычного текста на переносы строк."""
    normalized = _BR_TAG.sub("\n", segment)
    normalized = _BLOCK_CLOSE_TAG.sub(_BLANK_LINES, normalized)
    normalized = _BLOCK_OPEN_TAG.sub("", normalized)
    return _EXTRA_BLANK_LINES.sub(_BLANK_LINES, normalized)


def _normalize_llm_block_tags(text: str) -> str:
    """Заменяет блочные HTML-теги LLM обычными переносами строк.

    Модель иногда оформляет абзацы через ``<p>`` / ``<div>`` / ``<br>``. После
    экранирования такие теги видны игроку как ``&lt;p&gt;``, поэтому до
    экранирования ``<br>`` становится переносом, закрывающий тег блока — пустой
    строкой, а открывающий удаляется. Содержимое ``<code>`` и фенсов не
    меняется: там теги — часть листинга.
    """
    parts: list[str] = []
    position = 0
    for match in _CODE_SEGMENT.finditer(text):
        parts.append(_normalize_prose(text[position : match.start()]))
        parts.append(match.group(0))
        position = match.end()
    parts.append(_normalize_prose(text[position:]))
    return "".join(parts).strip()


def safe_html_with_code(text: str) -> str:
    """Безопасный HTML из текста LLM с сохранением парных тегов ``<code>``.

    Текст от модели отправляется с ``parse_mode="HTML"``, но в SQL-условиях
    встречаются ``<`` и ``>`` (``age > 18``, ``id <> 0``), а непарный символ
    роняет отправку в ``TelegramBadRequest: can't parse entities``. Поэтому
    экранируем весь текст через ``html.escape``, а затем возвращаем парные
    ``&lt;code&gt;`` / ``&lt;/code&gt;`` обратно в настоящие теги — так код остаётся
    моноширинным. Блочные теги абзацев (``<p>``, ``<div>``, ``<br>``) до
    экранирования нормализуются в обычные переносы строк.
    """
    normalized = _normalize_llm_block_tags(text)
    escaped = html.escape(normalized)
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
