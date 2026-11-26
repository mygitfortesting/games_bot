"""Клавиатуры и сигналы для игры «🐞 QA по базе знаний»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from common_keyboards import (
    MainButton,
    MainCb,
    add_button,
    add_number_buttons,
    build_menu,
    number_rows,
)


class QaCb(StrEnum):
    """Сигналы callback_data игры «QA по базе знаний»."""

    START = "it:qa-round"
    RULES = "it:qa-rules"
    NEXT = "it:qa-next"
    SHOW_ANSWER = "it:qa-show-answer"
    SAVE = "it:qa-save"
    TOPICS = "it:qa-topics"


class QaTopicCallback(CallbackData, prefix="qa_topic"):
    """Выбор конкретной темы базы знаний по её номеру в списке."""

    index: int


class QaButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 По всей базе", QaCb.START, None)
    TOPICS = ("📚 Выбрать тему", QaCb.TOPICS, None)
    RULES = ("📜 Правила игры", QaCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", QaCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", QaCb.SAVE, "success")
    SAVED = ("✅ Сохранено", QaCb.SAVE, None)
    # Следующий вопрос внутри закреплённой темы и «по всей базе» — разные подписи.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", QaCb.NEXT, None)
    ALL_BASE = ("🎲 По всей базе", QaCb.START, None)
    # Возврат ведёт на общий экран раздела «💻 IT-игры» из MENU_SCREENS.
    BACK_TO_IT = ("⬅️ К IT-играм", MainCb.MENU_IT_GAMES, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def qa_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры: вопрос по всей базе, выбор темы, правила и возврат."""
    return build_menu(
        QaButton.ALL_BASE,
        QaButton.TOPICS,
        QaButton.RULES,
        QaButton.BACK_TO_IT,
        sizes=(2, 2),
    )


def qa_topics_kb(total: int) -> InlineKeyboardMarkup:
    """Клавиатура списка тем: кнопки-номера 1..total и возврат назад.

    Номера собирает общий ``add_number_buttons`` с общим лимитом
    ``NUMBER_BUTTONS_PER_ROW`` кнопок в ряд (иначе неполный последний ряд
    схлопнулся бы с кнопками навигации). Нижние ряды ведут на экран игры
    и в раздел «💻 IT-игры».
    """
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, total, QaTopicCallback)
    add_button(builder, MainButton.QA_KB)
    add_button(builder, QaButton.BACK_TO_IT)
    builder.adjust(*number_rows(total), 1, 1)
    return builder.as_markup()


def qa_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: вопрос по всей базе, темы и возврат в IT."""
    return build_menu(
        QaButton.ALL_BASE,
        QaButton.TOPICS,
        QaButton.BACK_TO_IT,
        sizes=(2, 1),
    )


def qa_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат.

    ``in_topic=True`` — вопрос задан по закреплённой теме, поэтому следующая
    кнопка называется «➡️ Ещё по теме», иначе — «🎲 По всей базе».
    """
    next_button = QaButton.NEXT_IN_TOPIC if in_topic else QaButton.ALL_BASE
    return build_menu(
        QaButton.SHOW_ANSWER,
        QaButton.BACK_TO_IT,
        next_button,
        sizes=(1, 2),
    )


def qa_finished_kb(
    can_save: bool = False,
    saved: bool = False,
    in_topic: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура после раскрытия эталона: следующая кнопка, темы и возврат.

    Для владельца бота (``can_save=True``) добавляется кнопка отправки вопроса
    в приватный канал: «💾 В копилку» или «✅ Сохранено», если уже отправили.
    ``in_topic=True`` добавляет ряд «➡️ Ещё по теме» по закреплённой теме.
    """
    builder = InlineKeyboardBuilder()
    if can_save:
        add_button(builder, QaButton.SAVED if saved else QaButton.SAVE)
    if in_topic:
        add_button(builder, QaButton.NEXT_IN_TOPIC)
    add_button(builder, QaButton.ALL_BASE)
    add_button(builder, QaButton.TOPICS)
    add_button(builder, QaButton.BACK_TO_IT)
    # «🎲 По всей базе» и «📚 Выбрать тему» стоят в одном ряду, остальное — по одному.
    rows: list[int] = []
    if can_save:
        rows.append(1)
    if in_topic:
        rows.append(1)
    rows.extend((2, 1))
    builder.adjust(*rows)
    return builder.as_markup()
