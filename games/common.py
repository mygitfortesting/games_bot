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
# Сколько попыток даётся генерации и проверке ответа, пока не придёт валидный
# JSON от модели.
RETRY_ATTEMPTS = 2

# Блочные HTML-теги, которые иногда вставляет LLM: игроку их видеть не нужно,
# а Telegram их не понимает — абзацы превращаются в переносы строк.
_BR_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_CLOSE_TAG = re.compile(r"</(?:p|div)>\s*", re.IGNORECASE)
_BLOCK_OPEN_TAG = re.compile(r"<(?:p|div)>\s*", re.IGNORECASE)
_EXTRA_BLANK_LINES = re.compile(r"\n{3,}")
_BLANK_LINES = "\n\n"
# Плейсхолдер закрывающего ``</code>``: не содержит ``<`` / ``>``, поэтому
# ``html.escape`` его не тронет, а после экранирования он раскроется как текст.
_ESCAPED_CLOSE_PLACEHOLDER = "\x04"
# После ``_mark_lone_close_tags`` в тексте остались только парные ``<code>``: они
# вынуты отдельными кусками, а проза их больше не содержит.
_PROTECTED_SEGMENT = re.compile(
    r"(?P<kind>```.*?```)|<code>(?P<body>.*?)\x04",
    re.IGNORECASE | re.DOTALL,
)
# Теги ``<code>``, оставшиеся в прозе без пары: открывающий удаляется,
# закрывающий остаётся видимым текстом (``&lt;/code&gt;``).
_OPEN_CODE = re.compile(r"<code>", re.IGNORECASE)
_CLOSE_CODE = re.compile(r"</code>", re.IGNORECASE)
# Экранированный ``</code>`` без открывающего: игрок видит его текстом.
_ESCAPED_CLOSE_CODE = "&lt;/code&gt;"
# Закрывающий ``</code>`` внутри листинга или прозы — текст: прячем плейсхолдером.
_STRAY_CLOSE = _ESCAPED_CLOSE_PLACEHOLDER
# Парные жирные теги обычного текста; содержимое внутри экранируется.
_BOLD_TAG = re.compile(r"<(b|strong)>(.*?)</\1\s*>", re.IGNORECASE | re.DOTALL)
# Непарные жирные теги: их баланс проверяется для смысла, но экранируются все.
_BOLD_OPEN = re.compile(r"<(?:b|strong)>", re.IGNORECASE)
_BOLD_CLOSE = re.compile(r"</(?:b|strong)>", re.IGNORECASE)
# Парные одиночные кавычки — инлайн-код модели: внутри не может быть обратной
# кавычки, а тройные фенсы уже вырезаны в ``_PROTECTED_SEGMENT``.
_INLINE_CODE = re.compile(r"`([^`\n]+)`")


def marker(prefix: str, number: int) -> str:
    """Служебный маркер готового HTML-куска (в тексте LLM не встречается)."""
    return f"\x00{prefix}{number}\x00"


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
        "Уровень сложности — Junior: базовое понимание принципов, "
        "правильное объяснение основных понятий, "
        "простые практические проверки, распознавание очевидных ошибок."
    ),
    ItLevel.MIDDLE: (
        "Уровень сложности — Middle: самостоятельный анализ причин, "
        "обоснованный выбор методов, "
        "понимание метрик и ограничений, продуманные тестовые сценарии, "
        "обработка типичных ошибок и граничных случаев."
    ),
    ItLevel.SENIOR: (
        "Уровень сложности — Senior: архитектурное мышление, оценка компромиссов, "
        "системный подход к качеству и безопасности, "
        "понимание масштабирования и эксплуатации, "
        "аргументированный выбор стратегии."
    ),
}

# Общее правило для системных промптов IT-тренажёров: описание уровней живёт
# только в ``IT_LEVEL_HINTS`` и уходит в задание через ``build_level_hint``.
IT_LEVEL_DIRECTIVE_RULE = (
    "Уровень сложности задан в пользовательском запросе — строго соблюдай его "
    "и не предъявляй требования другого уровня."
)

# Ярлыки вердикта проверки ответа в сообщениях игроку.
CORRECT_LABEL = "✅ Верно"
PARTIAL_LABEL = "🟡 Частично верно"
WRONG_LABEL = "❌ Неверно"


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


def format_verdict_label(is_correct: bool, is_partial: bool) -> str:
    """Короткий ярлык вердикта проверки: верно / частично / неверно.

    Верный ответ важнее частичного: при ``is_correct=True`` любое значение
    ``is_partial`` даёт «✅ Верно». Общий хелпер заменяет семь одинаковых
    копий ``verdict_label`` из ``games/*/ai.py``.
    """
    if is_correct:
        return CORRECT_LABEL
    if is_partial:
        return PARTIAL_LABEL
    return WRONG_LABEL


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
    """Заменяет блочные HTML-теги обычного текста на переносы строк.

    ``<br>`` становится переносом, ``</p>`` / ``</div>`` — пустой строкой,
    открывающие ``<p>`` / ``<div>`` удаляются; лишние пустые строки схлопываются.
    """
    normalized = _BR_TAG.sub("\n", segment)
    normalized = _BLOCK_CLOSE_TAG.sub(_BLANK_LINES, normalized)
    normalized = _BLOCK_OPEN_TAG.sub("", normalized)
    return _EXTRA_BLANK_LINES.sub(_BLANK_LINES, normalized)


def _escape_scoped(text: str) -> str:
    """Экранирует ``<``, ``>`` и ``&``, не трогая кавычки (``quote=False``)."""
    return html.escape(text, quote=False)


class SafeHtmlHolder:
    """Хранит готовые фрагменты разметки и раскрывает их из маркеров.

    Маркер ``\\x00{prefix}N\\x00`` содержит только управляющие символы и ASCII:
    ``html.escape`` его не трогает, а номер куска не складывается случайно
    с числами из текста LLM.
    """

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._chunks: list[str] = []

    def hold(self, chunk: str) -> str:
        """Кладёт готовый HTML в хранилище и возвращает маркер."""
        self._chunks.append(chunk)
        return marker(self._prefix, len(self._chunks) - 1)

    def restore(self, text: str) -> str:
        """Раскрывает все маркеры в тексте на готовые фрагменты."""
        for number, chunk in enumerate(self._chunks):
            text = text.replace(marker(self._prefix, number), chunk)
        return text


def _render_prose(segment: str) -> str:
    """Превращает обычный текст (вне кода) в безопасный HTML для Telegram.

    Порядок важен: инлайн-кавычки становятся ``<code>`` ДО разбора жирных
    тегов. Иначе ``Код `<b>x</b>` `` дал бы живой ``<b>`` внутри кавычек.
    «Готовые» теги прячутся в маркеры, чтобы общее экранирование прозы
    их не тронуло. Лишние теги ``<code>`` без пары разбираются последними:
    только там остаются теги, которым не нашлось пары.
    """
    holder = SafeHtmlHolder("inline")
    with_code = _INLINE_CODE.sub(
        lambda match: _inline_code_chunk(match, holder),
        _normalize_prose(segment),
    )
    bolded = _BOLD_TAG.sub(
        lambda match: holder.hold(f"<b>{_escape_scoped(match.group(2))}</b>"),
        with_code,
    )
    # В прозе остались только теги без пары: открывающий удаляется, а закрывающий
    # прячется в отдельный маркер и раскроется уже после экранирования.
    stray = SafeHtmlHolder("stray")
    without_opens = _OPEN_CODE.sub("", bolded)
    with_lone_closes = _CLOSE_CODE.sub(
        lambda _match: stray.hold(_ESCAPED_CLOSE_CODE),
        without_opens,
    )
    return stray.restore(holder.restore(_escape_scoped(with_lone_closes)))


def _inline_code_chunk(match: re.Match[str], holder: SafeHtmlHolder) -> str:
    """Готовит ``<code>`` из пары обратных кавычек.

    Если внутри непарный жирный тег (`` `<strong>` ``), текст остаётся как есть:
    Telegram не понимает половину тега, а прятать его в экранированный код
    значило бы придумывать за модель. Тело берётся из исходного текста, поэтому
    `` `<b>x</b>` `` — сбалансированный тег — становится кодом с экранированием.
    """
    body = match.group(1)
    if len(_BOLD_OPEN.findall(body)) != len(_BOLD_CLOSE.findall(body)):
        return holder.hold(match.group(0))
    return holder.hold(f"<code>{_escape_scoped(body)}</code>")


def _protected_chunk(match: re.Match[str]) -> str:
    """Готовит HTML-кусок для фенса или парного ``<code>...</code>``.

    Фенс сохраняется целиком, а в теле листинга экранируется только текст:
    вложенный ``</code>`` становится видимым ``&lt;/code&gt;``.
    """
    kind = match.group("kind")
    if kind is not None:
        return _escape_scoped(kind)
    body = _OPEN_CODE.sub("", match.group("body"))
    body = _CLOSE_CODE.sub(_ESCAPED_CLOSE_PLACEHOLDER, body)
    return f"<code>{_escape_scoped(body)}</code>".replace(
        _ESCAPED_CLOSE_PLACEHOLDER, _ESCAPED_CLOSE_CODE
    )


def safe_html_with_code(text: str) -> str:
    """Безопасный HTML из текста LLM с сохранением ``<code>`` и ``<b>``.

    Текст от модели уходит с ``parse_mode="HTML"``, но в SQL-условиях
    встречаются ``<`` и ``>`` (``age > 18``, ``id <> 0``), а непарный символ
    роняет отправку в ``TelegramBadRequest: can't parse entities``. Поэтому
    текст прогоняется по шагам:

    1. Тройные фенсы и парные ``<code>...</code>`` рендерятся отдельно: внутри
       них экранируются только ``<``, ``>`` и ``&``, обратные кавычки не трогаются,
       вложенные ``<code>`` не появляются.
    2. В обычном тексте инлайн-кавычки становятся ``<code>`` до разбора жирных
       тегов, ``<br>`` и ``<p>`` / ``<div>`` — переносами, парные ``<b>`` /
       ``<strong>`` — жирным, непарные жирные теги экранируются.
    3. Непарные теги ``<code>`` не выживают ни в одном проходе: открывающий
       удаляется, закрывающий возвращается уже экранированным (``&lt;/code&gt;``)
       после всех ``html.escape`` — двойного экранирования не бывает.

    Экранирование везде с ``quote=False``: обычные кавычки и апострофы
    остаются как есть, игрок не видит ``&#x27;`` вместо ``'``.
    """
    hidden = _mark_lone_close_tags(text)
    chunks: list[str] = []
    prose_parts: list[str] = []
    position = 0
    for match in _PROTECTED_SEGMENT.finditer(hidden):
        prose_parts.append(_render_prose(hidden[position : match.start()]))
        chunks.append(_protected_chunk(match))
        prose_parts.append(marker("block", len(chunks)))
        position = match.end()
    prose_parts.append(_render_prose(hidden[position:]))

    rendered = "".join(prose_parts)
    for number, chunk in enumerate(chunks, start=1):
        rendered = rendered.replace(marker("block", number), chunk)
    return rendered.replace(_STRAY_CLOSE, _ESCAPED_CLOSE_CODE).strip()


def _mark_lone_close_tags(text: str) -> str:
    """Заменяет маркером лишние ``</code>`` и удаляет лишние ``<code>``.

    Пар считается по количеству тегов: если закрывающих больше, лишние
    прячутся под маркер и вернутся видимым текстом после экранирования;
    если больше открывающих, лишние удаляются.
    """
    opens = len(_OPEN_CODE.findall(text))
    closes = len(_CLOSE_CODE.findall(text))
    hidden = _CLOSE_CODE.sub(_STRAY_CLOSE, text)
    for _ in range(max(opens - closes, 0)):
        hidden = _OPEN_CODE.sub("", hidden, count=1)
    return hidden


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
