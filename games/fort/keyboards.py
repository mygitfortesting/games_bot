"""Клавиатуры и сигналы для игры «🗝 Загадки Старца Фура»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    build_menu,
)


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
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_FORT, None)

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


def fort_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время решения загадки: сдаться или в меню игры."""
    return build_menu(
        FortButton.BACK,
        FortButton.GIVE_UP,
        sizes=(2,),
    )


def fort_round_kb() -> InlineKeyboardMarkup:
    """Единая клавиатура для правил и экрана после ответа: меню игры и старт."""
    return build_menu(
        FortButton.BACK,
        FortButton.START,
        sizes=(2,),
    )
