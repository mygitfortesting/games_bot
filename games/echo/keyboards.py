from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from common_keyboards import (
    RULES_BUTTON_TEXT,
    MainButton,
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
    NEXT = ("➡️ Следующий кейс", EchoCb.START, "success")

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


class EchoCallback(CallbackData, prefix="echo"):
    """Фабрика callback_data с номером выбранного варианта (choice)."""

    choice: int


# Клавиатура для игры 🪞 Эхо-механизм
def lab_eho_keyboard() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Эхо»."""
    return build_menu(
        EchoButton.RULES,
        EchoButton.START,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 1),
    )


# Правила для игры 🪞 Эхо-механизм
def lab_echo_rule() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: начать игру или вернуться в меню."""
    return build_menu(
        EchoButton.START,
        MainButton.BACK_TO_MAIN,
    )


def lab_echo_answer_keyboard(options: list[str]) -> InlineKeyboardMarkup:
    """Ряд цифр 1..N для «Эхо» + кнопки навигации из Enum."""
    builder = InlineKeyboardBuilder()
    # Ряд кнопок-цифр: каждая упаковывает номер варианта через EchoCallback.
    add_number_buttons(builder, len(options), EchoCallback)
    add_button(builder, EchoButton.NEXT)
    add_button(builder, MainButton.BACK_TO_MAIN)
    # Номера — общим лимитом в ряд, навигация — отдельными рядами.
    builder.adjust(*number_rows(len(options)), 1, 1)
    return builder.as_markup()


# Клавиатура после ответа в игру 🪞 Эхо: сыграть ещё раунд или вернуться в меню
def echo_after_answer_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура после ответа: сыграть ещё раунд или вернуться в меню."""
    return build_menu(EchoButton.NEXT, MainButton.BACK_TO_MAIN)
