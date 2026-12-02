from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    build_menu,
)


class CourageCb(StrEnum):
    """Все callback_data игры «Тренажёр смелости»."""

    RULES = "lab:courage-rules"
    START = "lab:courage-start"


class CourageButton(Enum):
    """Кнопки игры: значение — кортеж (текст, callback_data, стиль)."""

    RULES = (RULES_BUTTON_TEXT, CourageCb.RULES, None)
    START = ("Сгенерировать случай", CourageCb.START, None)
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_COURAGE, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def courage_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Тренажёр смелости»: возврат в раздел провокативных игр."""
    return build_menu(
        CourageButton.START,
        CourageButton.RULES,
        MainButton.BACK_TO_PROV,
        sizes=(2, 1),
    )


def courage_round_kb() -> InlineKeyboardMarkup:
    """Единая клавиатура для правил, активного вопроса и экрана после ответа."""
    return build_menu(CourageButton.BACK, CourageButton.START, sizes=(2,))
