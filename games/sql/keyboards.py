"""Клавиатуры и сигналы для игры «🗄 SQL-тренажёр»."""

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
    add_number_buttons,
    build_menu,
    number_rows,
    text_button,
)
from games.common import ItLevel


class SqlCb(StrEnum):
    """Сигналы callback_data игры «SQL-тренажёр».

    Внутренние сигналы никогда не совпадают с ``MainCb.IT_SQL`` (``it:sql-open``):
    это отдельный сигнал открытия экрана игры из меню, иначе фильтр экрана
    в ``MENU_SCREENS`` перехватил бы старт раунда.
    """

    START = "it:sql-round"
    RULES = "it:sql-rules"
    NEXT = "it:sql-next"
    SHOW_ANSWER = "it:sql-show-answer"
    SAVE = "it:sql-save"
    TOPICS = "it:sql-topics"


class SqlTopicCallback(CallbackData, prefix="sql_topic"):
    """Выбор конкретной темы тренажёра по её номеру в списке."""

    index: int


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: `callback_data` совпадает с «💾 В копилку»,
    а такой дубль внутри одного `*Button` запрещён.
    """
    return text_button("✅ Сохранено", cb)


class SqlButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Случайная задача", SqlCb.START, None)
    TOPICS = ("📚 Выбрать тему", SqlCb.TOPICS, None)
    RULES = (RULES_BUTTON_TEXT, SqlCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", SqlCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", SqlCb.SAVE, "success")
    # Следующая задача внутри закреплённой темы.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", SqlCb.NEXT, None)
    # Возврат на стартовый экран самой игры (открывается сигналом MainCb.IT_SQL).
    # В cb кладём именно строковый сигнал, а не Enum MainButton: иначе в
    # callback_data уйдёт кортеж ("('🗄 SQL-тренажёр', ...)") и кнопка сломается.
    BACK = (BACK_BUTTON_TEXT, MainCb.IT_SQL, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def sql_menu_kb(current_level: ItLevel = ItLevel.MIDDLE) -> InlineKeyboardMarkup:
    """Стартовое меню игры: задача, выбор темы, уровень, возврат и правила.

    Это меню игры, поэтому возврат ведёт в раздел «💻 IT-игры»
    (``MainButton.BACK_TO_IT``), а не в саму игру. Ряд уровней меняет сложность
    задач и ревью (``scope="sql"``).
    """
    builder = InlineKeyboardBuilder()
    add_button(builder, SqlButton.START)
    add_button(builder, SqlButton.TOPICS)
    add_it_level_row(builder, current_level, "sql")
    add_button(builder, MainButton.BACK_TO_IT)
    add_button(builder, SqlButton.RULES)
    builder.adjust(2, 3, 2)
    return builder.as_markup()


def sql_topics_kb(total: int) -> InlineKeyboardMarkup:
    """Клавиатура списка тем: кнопки-номера 1..total и навигация.

    Номера собирает общий ``add_number_buttons`` с общим лимитом
    ``NUMBER_BUTTONS_PER_ROW`` кнопок в ряд (иначе неполный последний ряд
    схлопнулся бы с кнопками навигации).
    """
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, total, SqlTopicCallback)
    add_button(builder, SqlButton.BACK)
    add_button(builder, SqlButton.START)
    builder.adjust(
        *number_rows(total),
        2,
    )
    return builder.as_markup()


def sql_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: случайная задача, темы и возврат в меню игры."""
    return build_menu(
        SqlButton.START,
        SqlButton.TOPICS,
        SqlButton.BACK,
        sizes=(2, 1),
    )


def sql_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат.

    Возврат в меню игры («🔙 В начало») всегда замыкает клавиатуру отдельным
    нижним рядом: раунд закрывается кнопкой, а не уходом из игры.
    """
    buttons: list[ButtonSpec] = [SqlButton.SHOW_ANSWER, SqlButton.START]
    if in_topic:
        buttons.append(SqlButton.NEXT_IN_TOPIC)
    buttons.append(SqlButton.BACK)
    return build_menu(*buttons, sizes=(2, 2))


def sql_finished_kb(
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
            saved_button(SqlCb.SAVE) if saved else SqlButton.SAVE,
        )
    if in_topic:
        add_button(builder, SqlButton.NEXT_IN_TOPIC)
    add_button(builder, SqlButton.START)
    add_button(builder, SqlButton.TOPICS)
    add_button(builder, SqlButton.BACK)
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
    "SqlButton",
    "SqlCb",
    "SqlTopicCallback",
    "sql_finished_kb",
    "sql_menu_kb",
    "sql_rule_kb",
    "sql_solving_kb",
    "sql_topics_kb",
]
