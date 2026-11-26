"""Клавиатуры и сигналы для игры «🕵️ Детективная логика»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import RULES_BUTTON_TEXT, MainButton, MainCb, build_menu


class RiddleCb(StrEnum):
    """Сигналы callback_data игры «Детективная логика»."""

    RULES = "riddle:rules"
    START = "riddle:start"
    GIVE_UP = "riddle:give-up"


class RiddleButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🕵️ Начать расследование", RiddleCb.START, None)
    RULES = (RULES_BUTTON_TEXT, RiddleCb.RULES, None)
    GIVE_UP = ("🏳️ Я сдаюсь!", RiddleCb.GIVE_UP, "danger")
    # Внутренние окна игры ведут в меню самой игры, а не в главное меню.
    BACK = ("⬅️ К меню игры", MainCb.MENU_RIDDLE, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def riddle_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Детективная логика»."""
    return build_menu(
        RiddleButton.START,
        RiddleButton.RULES,
        MainButton.BACK_TO_LOGIC,
        sizes=(2, 1),
    )


def riddle_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил."""
    return build_menu(
        RiddleButton.START,
        RiddleButton.BACK,
        sizes=(1, 1),
    )


def riddle_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время разгадывания: сдаться или вернуться в меню игры."""
    return build_menu(
        RiddleButton.GIVE_UP,
        RiddleButton.BACK,
        sizes=(1, 1),
    )


def riddle_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после победы или сдачи: новое дело или меню игры."""
    return build_menu(
        RiddleButton.START,
        RiddleButton.BACK,
        sizes=(1, 1),
    )
