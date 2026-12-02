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
    START = "lab:devil-start"
    FINISH = "lab:devil-finish"


class DevilButton(Enum):
    """Кнопки игры: значение — кортеж (текст, callback_data, стиль)."""

    RULES = (RULES_BUTTON_TEXT, DevilCb.RULES, None)
    START = ("▶️ Начать", DevilCb.START, None)
    FINISH = ("🏁 Завершить спор", DevilCb.FINISH, None)
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_DEVIL, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def devil_menu_kb() -> InlineKeyboardMarkup:
    """Меню игры: «▶️ Начать», правила и возврат в раздел провокативных игр.

    Это меню игры, поэтому возврат ведёт в свой раздел
    (``MainButton.BACK_TO_PROV``), а не в главное меню.
    """
    return build_menu(
        DevilButton.START,
        DevilButton.RULES,
        MainButton.BACK_TO_PROV,
        sizes=(2, 1),
    )


def devil_rules_kb() -> InlineKeyboardMarkup:
    """Клавиатура экрана правил: «🔙 В начало» и «▶️ Начать» в один ряд."""
    return build_menu(DevilButton.BACK, DevilButton.START, sizes=(2,))


def devil_debating_kb() -> InlineKeyboardMarkup:
    """Клавиатура активного спора: завершить досрочно и вернуться в меню игры."""
    return build_menu(
        DevilButton.FINISH,
        DevilButton.BACK,
        sizes=(2,),
    )


def devil_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после финального разбора: возврат и новый спор через «Начать»."""
    return build_menu(DevilButton.BACK, DevilButton.START, sizes=(2,))
