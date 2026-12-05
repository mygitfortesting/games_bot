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
from collections.abc import Awaitable, Callable, Collection, Sequence
from enum import StrEnum
from typing import Any, Protocol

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


async def edit_or_send(
    message: types.Message,
    text: str,
    reply_markup: types.InlineKeyboardMarkup,
    *,
    parse_mode: str | None = "HTML",
) -> None:
    """Правит сообщение бота, а если Telegram не даёт — присылает новое.

    ``edit_text`` падает ``TelegramBadRequest``, когда сообщение устарело или
    не редактируется (``message is not modified``). В этом случае игроку
    приходит новое сообщение, а не сообщение о «перегруженной нейросети».
    """
    try:
        await message.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except TelegramBadRequest:
        await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)


async def current_level(state: FSMContext) -> ItLevel:
    """Уровень сложности из FSM (Middle, если игрок ещё не выбирал)."""
    return get_it_level(await state.get_data())


def topics_text(titles: Sequence[str], title: str) -> str:
    """Нумерованный список тем с HTML-экранированием названий."""
    return numbered_topics_text(title, titles, escape=safe_html_with_code)


def topic_from_number(
    raw: str,
    titles: Sequence[str],
    valid: Collection[str],
) -> str | None:
    """Тема по введённому в чат номеру или ``None``, если номер не подходит.

    Номер нумеруется с единицы, а сохранённый список тем мог устареть: выбранная
    тема обязана быть в актуальном наборе ``valid``.
    """
    text = raw.strip()
    if not text.isdigit():
        return None
    number = int(text)
    if not 1 <= number <= len(titles):
        return None
    title = titles[number - 1]
    return title if title in valid else None


def normalize_task_type(
    value: str,
    task_types: Sequence[str],
    *,
    predict_markers: Sequence[str],
    fallback: Callable[[Sequence[str]], str],
) -> str:
    """Приводит формат задачи от модели к одной из подписей ``task_types``.

    ``task_types`` — три подписи в порядке (написать, найти баг, предсказать);
    ``predict_markers`` — ключевые слова формата «предсказать», отличающиеся
    у тренажёров; ``fallback`` — выбор случайного формата, если маркеров нет.
    """
    write_type, bug_type, predict_type = task_types
    lowered = value.strip().lower()
    if "баг" in lowered or "шибк" in lowered or "🐞" in value:
        return bug_type
    if any(marker in lowered for marker in predict_markers) or "🔮" in value:
        return predict_type
    if "напиш" in lowered or "✍" in value:
        return write_type
    return fallback(task_types)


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


class TaskWithTaskType(Protocol):
    """Модель задачи IT-тренажёра: тема, формат, условие, эталон и модель.

    Поля только для чтения: frozen-dataclass игр их не переписывает.
    """

    @property
    def topic(self) -> str: ...

    @property
    def task_type(self) -> str: ...

    @property
    def prompt_text(self) -> str: ...

    @property
    def answer(self) -> str: ...

    @property
    def model_name(self) -> str: ...


def task_card_body(
    emoji: str,
    tag: str,
    task: TaskWithTaskType,
    level: ItLevel,
    last_review: str = "",
) -> str:
    """Карточка копилки задачи IT-тренажёра: тема, формат, условие и эталон.

    Все тексты от LLM проходят через :func:`safe_html_with_code`: символы ``<`` и
    ``>`` (SQL-условия, листинги, редиректы) не должны ломать HTML-разметку.
    К тегу добавляется короткая метка уровня: ``#sql_база · Senior``.
    """
    lines = (
        f"{emoji} <b>Тема:</b> {safe_html_with_code(task.topic)}",
        f"🎯 <b>Формат:</b> {safe_html_with_code(task.task_type)}",
        "",
        "❓ <b>Задача:</b>",
        safe_html_with_code(task.prompt_text),
        "",
        "📖 <b>Эталон:</b>",
        safe_html_with_code(task.answer),
    )
    return save_card_body(f"{tag} · {level.tag}", lines, last_review)


# Сообщения копилки IT-игр: общий текст отказов и подтверждения.
ROUND_EXPIRED_TEXT = "Задача уже устарела — запусти новую"
NO_BOT_TEXT = "Бот недоступен, попробуй ещё раз"
SEND_CARD_FAILED_TEXT = "Не удалось отправить карточку в канал"
CARD_SAVED_TEXT = "Сохранено в канал ✅"


async def save_card_to_channel(
    callback: types.CallbackQuery,
    state: FSMContext,
    card: str | None,
    finished_kb: Callable[[bool, bool, bool], types.InlineKeyboardMarkup],
    *,
    in_topic: bool,
    saved_key: str,
) -> None:
    """Отправляет карточку в канал-копилку владельцу и помечает кнопку нажатой.

    ``card`` — готовая карточка (``None``, если раунд устарел), ``finished_kb`` —
    фабрика клавиатуры после эталона. Повторный клик «✅ Сохранено» не дублирует
    карточку: флаг ``saved_key`` в FSM гасит повторную отправку.
    """
    from_user = callback.from_user
    if from_user is None or not is_admin(from_user.id):
        await callback.answer()
        return

    chat_id = save_chat_id()
    if not chat_id:
        await callback.answer(NO_SAVE_CHAT_TEXT, show_alert=True)
        return

    data = await state.get_data()
    if data.get(saved_key):
        await callback.answer(CARD_SAVED_TEXT)
        return

    if card is None:
        await callback.answer(ROUND_EXPIRED_TEXT, show_alert=True)
        return

    bot = callback.bot
    if bot is None:
        await callback.answer(NO_BOT_TEXT, show_alert=True)
        return

    try:
        await bot.send_message(
            chat_id=chat_id,
            text=card,
            parse_mode="HTML",
            disable_notification=True,
        )
    except TelegramBadRequest:
        await callback.answer(SEND_CARD_FAILED_TEXT, show_alert=True)
        return

    await state.update_data({saved_key: True})
    message = callback.message
    if isinstance(message, types.Message):
        with contextlib.suppress(TelegramBadRequest):
            await message.edit_reply_markup(
                reply_markup=finished_kb(True, True, in_topic)
            )
    await callback.answer(CARD_SAVED_TEXT)
