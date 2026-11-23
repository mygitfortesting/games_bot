from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainButton, build_menu


class CourageCb(StrEnum):
    RULES = "lab:courage-rules"
    START = "lab:courage-start"


class CourageButton(Enum):
    RULES = ("Правила игры", CourageCb.RULES, None)
    START = ("Сгенерировать случай", CourageCb.START, None)
    NEXT = ("➡️ Следующий кейс", CourageCb.START, "success")

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def courage_menu_kb() -> InlineKeyboardMarkup:
    return build_menu(
        CourageButton.START,
        CourageButton.RULES,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 1),
    )


def courage_rule_kb() -> InlineKeyboardMarkup:
    return build_menu(CourageButton.START, MainButton.BACK_TO_MAIN)


def courage_after_reply_kb() -> InlineKeyboardMarkup:
    return build_menu(CourageButton.NEXT, MainButton.BACK_TO_MAIN)
