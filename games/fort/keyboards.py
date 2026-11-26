"""Клавиатуры и сигналы для игры «🗝 Загадки Старца Фура»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import RULES_BUTTON_TEXT, MainButton, MainCb, build_menu


class FortCb(StrEnum):
    """Сигналы callback_data игры «Загадки Старца Фура»."""

    RULES = "fort:rules"
    START = "fort:start"
    GIVE_UP = "fort:give-up"


class FortButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🗝 Войти в башню", FortCb.START, None)
    RULES = (RULES_BUTTON_TEXT, FortCb.RULES, None)
    GIVE_UP = ("🏳️ Я сдаюсь", FortCb.GIVE_UP, "danger")
    # Внутренние окна игры ведут в меню самой игры, а не в главное меню.
    BACK = ("⬅️ К меню игры", MainCb.LAB_FORT, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def fort_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Загадки Старца Фура»."""
    return build_menu(
        FortButton.START,
        FortButton.RULES,
        MainButton.BACK_TO_LOGIC,
        sizes=(2, 1),
    )


def fort_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил Старца Фура."""
    return build_menu(
        FortButton.START,
        FortButton.BACK,
        sizes=(1, 1),
    )


def fort_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время решения загадки: сдаться или в меню игры."""
    return build_menu(
        FortButton.GIVE_UP,
        FortButton.BACK,
        sizes=(1, 1),
    )


def fort_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после победы или сдачи: новая загадка или меню игры."""
    return build_menu(
        FortButton.START,
        FortButton.BACK,
        sizes=(1, 1),
    )
