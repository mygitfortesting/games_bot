from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainButton, MainCb, build_menu


class CourageCb(StrEnum):
    """Все callback_data игры «Тренажёр смелости»."""

    RULES = "lab:courage-rules"
    START = "lab:courage-start"


class CourageButton(Enum):
    """Кнопки игры: значение — кортеж (текст, callback_data, стиль)."""

    RULES = ("Правила игры", CourageCb.RULES, None)
    START = ("Сгенерировать случай", CourageCb.START, None)
    NEXT = ("➡️ Следующий кейс", CourageCb.START, "success")
    BACK = ("⬅️ К меню игры", MainCb.LAB_COURAGE, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def courage_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Тренажёр смелости»."""
    return build_menu(
        CourageButton.START,
        CourageButton.RULES,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 1),
    )


def courage_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил игры."""
    return build_menu(CourageButton.START, CourageButton.BACK, sizes=(2,))


def courage_after_reply_kb() -> InlineKeyboardMarkup:
    """Клавиатура после оценки ответа: новый кейс или выход в меню."""
    return build_menu(CourageButton.NEXT, CourageButton.BACK, sizes=(2,))
