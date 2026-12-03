"""Клавиатуры и сигналы для игры «🐞 QA по базе знаний»."""

from enum import Enum, StrEnum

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


class QaCb(StrEnum):
    """Сигналы callback_data игры «QA по базе знаний»."""

    START = "it:qa-round"
    RULES = "it:qa-rules"
    NEXT = "it:qa-next"
    SHOW_ANSWER = "it:qa-show-answer"
    SAVE = "it:qa-save"
    TOPICS = "it:qa-topics"


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: `callback_data` совпадает с «💾 В копилку»,
    а такой дубль внутри одного `*Button` запрещён.
    """
    return text_button("✅ Сохранено", cb)


class QaButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 По всей базе", QaCb.START, None)
    TOPICS = ("📚 Выбрать тему", QaCb.TOPICS, None)
    RULES = (RULES_BUTTON_TEXT, QaCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", QaCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", QaCb.SAVE, "success")
    # Следующий вопрос внутри закреплённой темы — отдельный сигнал.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", QaCb.NEXT, None)
    BACK_TO_QA_MENU = (BACK_BUTTON_TEXT, MainCb.IT_QA_KB, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def qa_menu_kb(current_level: ItLevel = ItLevel.MIDDLE) -> InlineKeyboardMarkup:
    """Стартовое меню игры: вопрос, выбор темы, уровень, правила и возврат.

    Это меню игры, поэтому возврат ведёт в раздел «💻 IT-игры»
    (``MainButton.BACK_TO_IT``), а не в саму игру. Ряд уровней меняет сложность
    вопросов и разбора ответа (``scope="qa"``).
    """
    builder = InlineKeyboardBuilder()
    add_it_level_row(builder, current_level, "qa")
    add_button(builder, QaButton.START)
    add_button(builder, QaButton.TOPICS)
    add_button(builder, QaButton.RULES)
    add_button(builder, MainButton.BACK_TO_IT)
    builder.adjust(2, 3, 2)
    return builder.as_markup()


def qa_topics_kb() -> InlineKeyboardMarkup:
    """Клавиатура выбора темы: запуск по всей базе и возврат в меню игры.

    Темы выбираются вводом номера в чат, поэтому кнопок-номеров здесь нет:
    клавиатура остаётся компактной при любой длине списка тем.
    """
    return build_menu(
        QaButton.START,
        QaButton.BACK_TO_QA_MENU,
        sizes=(1, 1),
    )


def qa_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: вопрос по всей базе, темы и возврат в меню игры."""
    return build_menu(
        QaButton.START,
        QaButton.TOPICS,
        QaButton.BACK_TO_QA_MENU,
        sizes=(2, 1),
    )


def qa_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат."""
    buttons: list[ButtonSpec] = [QaButton.SHOW_ANSWER]
    if in_topic:
        buttons.append(QaButton.NEXT_IN_TOPIC)
    buttons.extend((QaButton.BACK_TO_QA_MENU, QaButton.START))
    return build_menu(*buttons, sizes=(2, 2))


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
        add_button(
            builder,
            saved_button(QaCb.SAVE) if saved else QaButton.SAVE,
        )
    if in_topic:
        add_button(builder, QaButton.NEXT_IN_TOPIC)
    add_button(builder, QaButton.START)
    add_button(builder, QaButton.TOPICS)
    add_button(builder, QaButton.BACK_TO_QA_MENU)
    # «🎲 По всей базе» и «📚 Выбрать тему» стоят в одном ряду, остальное — по одному.
    rows: list[int] = []
    if can_save:
        rows.append(1)
    if in_topic:
        rows.append(1)
    rows.extend((2, 1))
    builder.adjust(*rows)
    return builder.as_markup()
