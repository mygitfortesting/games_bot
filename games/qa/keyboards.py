"""Клавиатуры и сигналы для игры «🐞 QA по базе знаний»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainCb, build_menu


class QaCb(StrEnum):
    """Сигналы callback_data игры «QA по базе знаний»."""

    START = "it:qa-start"
    RULES = "it:qa-rules"
    NEXT = "it:qa-next"
    SHOW_ANSWER = "it:qa-show-answer"


class QaButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🐞 Запустить раунд", QaCb.START, None)
    RULES = ("📜 Правила игры", QaCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", QaCb.SHOW_ANSWER, "primary")
    NEXT = ("➡️ Следующий вопрос", QaCb.NEXT, None)
    # Возврат ведёт на общий экран раздела «💻 IT-игры» из MENU_SCREENS.
    BACK_TO_IT = ("⬅️ К IT-играм", MainCb.MENU_IT_GAMES, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def qa_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры: запуск раунда, правила и возврат в раздел IT."""
    return build_menu(
        QaButton.START,
        QaButton.RULES,
        QaButton.BACK_TO_IT,
        sizes=(2, 1),
    )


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


def qa_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после раскрытия эталона: следующий вопрос или возврат."""
    return build_menu(
        QaButton.NEXT,
        QaButton.BACK_TO_IT,
        sizes=(1, 1),
    )
