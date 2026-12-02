"""Клавиатуры и сигналы для игры «🧊 Детектор манипуляций»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    add_button,
    add_number_buttons,
    build_menu,
    number_rows,
)


class ManipulationCb(StrEnum):
    """Сигналы callback_data игры «Детектор манипуляций»."""

    RULES = "lab:manipulation-rules"
    START = "lab:manipulation-start"
    EXAMPLE = "lab:manipulation-example"


class ManipulationCallback(CallbackData, prefix="manip"):
    """Фабрика callback_data с номером выбранного приёма (0..3)."""

    choice: int


class ManipulationButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Новая ситуация", ManipulationCb.START, None)
    RULES = (RULES_BUTTON_TEXT, ManipulationCb.RULES, None)
    EXAMPLE = ("📖 Пример ответа", ManipulationCb.EXAMPLE, None)
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_MANIPULATION, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def manipulation_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры: возврат в раздел провокативных игр."""
    return build_menu(
        ManipulationButton.START,
        ManipulationButton.RULES,
        MainButton.BACK_TO_PROV,
        sizes=(2, 1),
    )


def manipulation_round_kb() -> InlineKeyboardMarkup:
    """Клавиатура правил и экрана после ответа: в меню игры или новый раунд."""
    return build_menu(ManipulationButton.BACK, ManipulationButton.START, sizes=(2,))


def manipulation_answers_kb(options: list[str]) -> InlineKeyboardMarkup:
    """Ряд цифр 1..N для выбора приёма + нижний ряд навигации из двух кнопок."""
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, len(options), ManipulationCallback)
    add_button(builder, ManipulationButton.BACK)
    add_button(builder, ManipulationButton.START)
    builder.adjust(*number_rows(len(options)), 2)
    return builder.as_markup()


def manipulation_replying_kb() -> InlineKeyboardMarkup:
    """Клавиатура шага ответа: подсказка-эталон (пропуск) и возврат в меню."""
    return build_menu(
        ManipulationButton.EXAMPLE,
        ManipulationButton.BACK,
        sizes=(2,),
    )
