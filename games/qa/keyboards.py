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
)

# Сколько кнопок-номеров тем помещаем в один ряд клавиатуры.
TOPICS_PER_ROW = 5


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

    START = ("🐞 Запустить раунд", QaCb.START, None)
    TOPICS = ("📚 Выбрать тему", QaCb.TOPICS, None)
    RULES = ("📜 Правила игры", QaCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", QaCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", QaCb.SAVE, "success")
    SAVED = ("✅ Сохранено", QaCb.SAVE, None)
    NEXT = ("➡️ Следующий вопрос", QaCb.NEXT, None)
    # Возврат ведёт на общий экран раздела «💻 IT-игры» из MENU_SCREENS.
    BACK_TO_IT = ("⬅️ К IT-играм", MainCb.MENU_IT_GAMES, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def qa_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры: запуск раунда, выбор темы, правила и возврат."""
    return build_menu(
        QaButton.START,
        QaButton.TOPICS,
        QaButton.RULES,
        QaButton.BACK_TO_IT,
        sizes=(2, 1, 1),
    )


def qa_topics_kb(total: int) -> InlineKeyboardMarkup:
    """Клавиатура списка тем: кнопки-номера 1..total и возврат назад.

    Номера собирает общий ``add_number_buttons``, раскладка по 5 в ряд задаётся
    явно в ``sizes``: иначе неполный последний ряд опускается с навигацией.
    Нижние ряды ведут на экран игры и в раздел «💻 IT-игры».
    """
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, total, QaTopicCallback)
    add_button(builder, MainButton.QA_KB)
    add_button(builder, MainButton.IT_GAMES)
    builder.adjust(*_topic_rows(total), 1, 1)
    return builder.as_markup()


def _topic_rows(total: int) -> list[int]:
    """Раскладка номеров темы: ряды по ``TOPICS_PER_ROW`` с коротким последним."""
    full_rows, remainder = divmod(total, TOPICS_PER_ROW)
    sizes = [TOPICS_PER_ROW] * full_rows
    if remainder:
        sizes.append(remainder)
    return sizes


def qa_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: запуск раунда и возврат в раздел IT."""
    return build_menu(
        QaButton.START,
        QaButton.BACK_TO_IT,
        sizes=(1, 1),
    )


def qa_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующий вопрос и возврат."""
    return build_menu(
        QaButton.SHOW_ANSWER,
        QaButton.NEXT,
        QaButton.BACK_TO_IT,
        sizes=(1, 1, 1),
    )


def qa_finished_kb(can_save: bool = False, saved: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура после раскрытия эталона: следующий вопрос или возврат.

    Для владельца бота (``can_save=True``) добавляется кнопка отправки вопроса
    в приватный канал: «💾 В копилку» или «✅ Сохранено», если уже отправили.
    """
    if can_save:
        save_button = QaButton.SAVED if saved else QaButton.SAVE
        return build_menu(
            save_button,
            QaButton.NEXT,
            QaButton.TOPICS,
            QaButton.BACK_TO_IT,
            sizes=(1, 1, 1, 1),
        )
    return build_menu(
        QaButton.NEXT,
        QaButton.TOPICS,
        QaButton.BACK_TO_IT,
        sizes=(1, 1, 1),
    )
