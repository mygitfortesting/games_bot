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


class EchoCb(StrEnum):
    """Callback-сигналы игры «Эхо-механизм»."""

    RULES = "lab:echo-rules"
    START = "lab:echo-start"


class EchoButton(Enum):
    """Кнопки игры: значение — кортеж (текст, callback_data, стиль)."""

    RULES = (RULES_BUTTON_TEXT, EchoCb.RULES, None)
    START = ("Сгенерировать высказывания", EchoCb.START, None)
    BACK = (BACK_BUTTON_TEXT, MainCb.LAB_ECHO, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


class EchoCallback(CallbackData, prefix="echo"):
    """Фабрика callback_data с номером выбранного варианта (choice)."""

    choice: int


def lab_eho_keyboard() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Эхо-механизм»: возврат в раздел провокативных игр."""
    return build_menu(
        EchoButton.START,
        EchoButton.RULES,
        MainButton.BACK_TO_PROV,
        sizes=(2, 1),
    )


def echo_round_kb() -> InlineKeyboardMarkup:
    """Единая клавиатура для правил и экрана после ответа."""
    return build_menu(EchoButton.BACK, EchoButton.START, sizes=(2,))


def lab_echo_answer_keyboard(options: list[str]) -> InlineKeyboardMarkup:
    """Ряд цифр 1..N для «Эхо» + нижний ряд навигации из двух кнопок."""
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, len(options), EchoCallback)
    add_button(builder, EchoButton.BACK)
    add_button(builder, EchoButton.START)
    builder.adjust(*number_rows(len(options)), 2)
    return builder.as_markup()
