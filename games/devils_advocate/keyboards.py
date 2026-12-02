"""Клавиатуры и сигналы для игры «🎭 Адвокат дьявола»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    build_menu,
)


class DevilCb(StrEnum):
    """Сигналы callback_data игры «Адвокат дьявола»."""

    RULES = "lab:devil-rules"
    RANDOM_THESIS = "lab:devil-random"
    FINISH = "lab:devil-finish"
    NEW_THESIS = "lab:devil-new"


class DevilButton(Enum):
    """Кнопки игры: значение — кортеж (текст, callback_data, стиль)."""

    RULES = (RULES_BUTTON_TEXT, DevilCb.RULES, None)
    RANDOM_THESIS = ("🎲 Случайный тезис", DevilCb.RANDOM_THESIS, None)
    FINISH = ("🏁 Завершить спор", DevilCb.FINISH, None)
    NEW_THESIS = ("🔄 Новый тезис", DevilCb.NEW_THESIS, None)
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_DEVIL, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def devil_menu_kb() -> InlineKeyboardMarkup:
    """Меню игры: случайный тезис и возврат в раздел провокативных игр.

    Это меню игры, поэтому возврат ведёт в свой раздел
    (``MainButton.BACK_TO_PROV``), а не в главное меню.
    """
    return build_menu(
        DevilButton.RANDOM_THESIS,
        DevilButton.RULES,
        MainButton.BACK_TO_PROV,
        sizes=(2, 1),
    )


def devil_debating_kb() -> InlineKeyboardMarkup:
    """Клавиатура активного спора: завершить досрочно и вернуться в меню игры."""
    return build_menu(
        DevilButton.FINISH,
        DevilButton.BACK,
        sizes=(2,),
    )


def devil_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после финального разбора: новый тезис и меню игры."""
    return build_menu(
        DevilButton.NEW_THESIS,
        DevilButton.BACK,
        sizes=(2,),
    )
