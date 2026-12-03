"""Клавиатуры и сигналы для игры «🌿 Git-тренажёр»."""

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


class GitCb(StrEnum):
    """Сигналы callback_data игры «Git-тренажёр».

    Внутренние сигналы никогда не совпадают с ``MainCb.IT_GIT``
    (``it:git``): это отдельный сигнал открытия экрана игры из меню,
    иначе фильтр экрана перехватил бы старт раунда.
    """

    START = "it:git-round"
    RULES = "it:git-rules"
    NEXT = "it:git-next"
    SHOW_ANSWER = "it:git-show-answer"
    SAVE = "it:git-save"
    TOPICS = "it:git-topics"


class GitTopicCallback(CallbackData, prefix="git_topic"):
    """Выбор конкретной темы тренажёра по её номеру в списке."""

    index: int


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: `callback_data` совпадает с «💾 В копилку»,
    а такой дубль внутри одного `*Button` запрещён.
    """
    return text_button("✅ Сохранено", cb)


class GitButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Случайная задача", GitCb.START, None)
    TOPICS = ("📚 Выбрать тему", GitCb.TOPICS, None)
    RULES = (RULES_BUTTON_TEXT, GitCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", GitCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", GitCb.SAVE, "success")
    # Следующая задача внутри закреплённой темы.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", GitCb.NEXT, None)
    # Возврат на стартовый экран самой игры (открывается MainCb.IT_GIT).
    # В cb кладём именно строковый сигнал, а не Enum MainButton: иначе в
    # callback_data уйдёт кортеж и кнопка сломается.
    BACK = (BACK_BUTTON_TEXT, MainCb.IT_GIT, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def git_menu_kb(
    current_level: ItLevel = ItLevel.MIDDLE,
) -> InlineKeyboardMarkup:
    """Стартовое меню игры: задача, выбор темы, уровень, возврат и правила.

    Это меню игры, поэтому возврат ведёт в раздел «💻 IT-игры»
    (``MainButton.BACK_TO_IT``), а не в саму игру. Ряд уровней меняет сложность
    задач и ревью (``scope="git"``).
    """
    builder = InlineKeyboardBuilder()
    add_it_level_row(builder, current_level, "git")
    add_button(builder, GitButton.START)
    add_button(builder, GitButton.TOPICS)
    add_button(builder, MainButton.BACK_TO_IT)
    add_button(builder, GitButton.RULES)
    builder.adjust(3, 2, 2)
    return builder.as_markup()


def git_topics_kb() -> InlineKeyboardMarkup:
    """Клавиатура выбора темы: запуск задачи и возврат в меню игры.

    Темы выбираются вводом номера в чат, поэтому кнопок-номеров здесь нет:
    клавиатура остаётся компактной при любой длине списка тем.
    """
    return build_menu(
        GitButton.START,
        GitButton.BACK,
        sizes=(1, 1),
    )


def git_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: задача, темы и возврат в меню игры."""
    return build_menu(
        GitButton.START,
        GitButton.TOPICS,
        GitButton.BACK,
        sizes=(2, 1),
    )


def git_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат.

    Возврат в меню игры («🔙 В начало») всегда замыкает клавиатуру отдельным
    нижним рядом: раунд закрывается кнопкой, а не уходом из игры.
    """
    buttons: list[ButtonSpec] = [GitButton.SHOW_ANSWER, GitButton.START]
    if in_topic:
        buttons.append(GitButton.NEXT_IN_TOPIC)
    buttons.append(GitButton.BACK)
    return build_menu(*buttons, sizes=(2, 2))


def git_finished_kb(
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
            saved_button(GitCb.SAVE) if saved else GitButton.SAVE,
        )
    if in_topic:
        add_button(builder, GitButton.NEXT_IN_TOPIC)
    add_button(builder, GitButton.START)
    add_button(builder, GitButton.TOPICS)
    add_button(builder, GitButton.BACK)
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
    "GitButton",
    "GitCb",
    "GitTopicCallback",
    "git_finished_kb",
    "git_menu_kb",
    "git_rule_kb",
    "git_solving_kb",
    "git_topics_kb",
    "saved_button",
]
