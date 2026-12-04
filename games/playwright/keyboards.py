"""Клавиатуры и сигналы для игры «🎭 Playwright-тренажёр»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    ButtonSpec,
    MainButton,
    MainCb,
    TextButtonSpec,
    add_button,
    add_it_level_row,
    build_menu,
    text_button,
)
from games.common import ItLevel


class PlaywrightCb(StrEnum):
    """Сигналы callback_data игры «Playwright-тренажёр».

    Внутренние сигналы никогда не совпадают с ``MainCb.IT_PLAYWRIGHT``
    (``it:playwright``): это отдельный сигнал открытия экрана игры из меню,
    иначе фильтр экрана перехватил бы старт раунда.
    """

    START = "it:pw-round"
    RULES = "it:pw-rules"
    NEXT = "it:pw-next"
    SHOW_ANSWER = "it:pw-show-answer"
    SAVE = "it:pw-save"
    TOPICS = "it:pw-topics"


class PlaywrightTopicCallback(CallbackData, prefix="pw_topic"):
    """Выбор конкретной темы тренажёра по её номеру в списке."""

    index: int


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: `callback_data` совпадает с «💾 В копилку»,
    а такой дубль внутри одного `*Button` запрещён.
    """
    return text_button("✅ Сохранено", cb)


class PlaywrightButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Случайная задача", PlaywrightCb.START, None)
    TOPICS = ("📚 Выбрать тему", PlaywrightCb.TOPICS, None)
    RULES = (RULES_BUTTON_TEXT, PlaywrightCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", PlaywrightCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", PlaywrightCb.SAVE, "success")
    # Следующая задача внутри закреплённой темы.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", PlaywrightCb.NEXT, None)
    # Возврат на стартовый экран самой игры (открывается MainCb.IT_PLAYWRIGHT).
    # В cb кладём именно строковый сигнал, а не Enum MainButton: иначе в
    # callback_data уйдёт кортеж и кнопка сломается.
    BACK = (BACK_BUTTON_TEXT, MainCb.IT_PLAYWRIGHT, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def playwright_menu_kb(
    current_level: ItLevel = ItLevel.MIDDLE,
) -> InlineKeyboardMarkup:
    """Стартовое меню игры: задача, выбор темы, уровень, возврат и правила.

    Это меню игры, поэтому возврат ведёт в раздел «💻 IT-игры»
    (``MainButton.BACK_TO_IT``), а не в саму игру. Ряд уровней меняет сложность
    задач и ревью (``scope="playwright"``).
    """
    builder = InlineKeyboardBuilder()
    add_it_level_row(builder, current_level, "playwright")
    add_button(builder, PlaywrightButton.START)
    add_button(builder, PlaywrightButton.TOPICS)
    add_button(builder, MainButton.BACK_TO_IT)
    add_button(builder, PlaywrightButton.RULES)
    builder.adjust(3, 2, 2)
    return builder.as_markup()


def playwright_topics_kb() -> InlineKeyboardMarkup:
    """Клавиатура выбора темы: запуск задачи и возврат в меню игры.

    Темы выбираются вводом номера в чат, поэтому кнопок-номеров здесь нет:
    клавиатура остаётся компактной при любой длине списка тем.
    """
    return build_menu(
        PlaywrightButton.BACK,
        PlaywrightButton.START,
        sizes=(2,),
    )


def playwright_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: задача, темы и возврат в меню игры."""
    return build_menu(
        PlaywrightButton.START,
        PlaywrightButton.TOPICS,
        PlaywrightButton.BACK,
        sizes=(2, 1),
    )


def playwright_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат.

    Возврат в меню игры («🔙 В начало») всегда замыкает клавиатуру отдельным
    нижним рядом: раунд закрывается кнопкой, а не уходом из игры.
    """
    buttons: list[ButtonSpec] = [
        PlaywrightButton.SHOW_ANSWER,
        PlaywrightButton.START,
        PlaywrightButton.BACK,
    ]
    if in_topic:
        buttons.append(PlaywrightButton.NEXT_IN_TOPIC)
    return build_menu(*buttons, sizes=(2, 2))


def playwright_finished_kb(
    can_save: bool = False,
    saved: bool = False,
    in_topic: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура после раскрытия эталона: следующая задача, темы и возврат.

    Для владельца бота (``can_save=True``) добавляется кнопка отправки задачи
    в приватный канал: «💾 В копилку» или «✅ Сохранено», если уже отправили.
    ``in_topic=True`` добавляет ряд «➡️ Ещё по теме» по закреплённой теме.
    """
    builder = InlineKeyboardBuilder()
    if can_save:
        add_button(
            builder,
            saved_button(PlaywrightCb.SAVE) if saved else PlaywrightButton.SAVE,
        )
    if in_topic:
        add_button(builder, PlaywrightButton.NEXT_IN_TOPIC)
    add_button(builder, PlaywrightButton.START)
    add_button(builder, PlaywrightButton.TOPICS)
    add_button(builder, PlaywrightButton.BACK)
    # «🎲 Случайная задача» и «📚 Выбрать тему» стоят в одном ряду.
    rows: list[int] = []
    if can_save:
        rows.append(1)
    if in_topic:
        rows.append(1)
    rows.extend((2, 1))
    builder.adjust(*rows)
    return builder.as_markup()


__all__ = [
    "PlaywrightButton",
    "PlaywrightCb",
    "PlaywrightTopicCallback",
    "playwright_finished_kb",
    "playwright_menu_kb",
    "playwright_rule_kb",
    "playwright_solving_kb",
    "playwright_topics_kb",
    "saved_button",
]
