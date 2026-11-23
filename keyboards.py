from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


# Фабрика динамических кнопок: упаковывает номер ответа (0, 1, 2 или 3)
class EchoCallback(CallbackData, prefix="echo"):
    choice: int


class Cb(StrEnum):
    """Все callback_data проекта в одном месте."""

    MENU_MAIN = "menu:main"
    MENU_PROV_LAB = "menu:lab"
    MENU_TRUTH = "menu:truth"
    MENU_THIRD = "menu:third"

    LAB_COURAGE = "lab:courage"
    LAB_PUZZLE = "lab:puzzle"
    LAB_ECHO = "lab:echo"

    LAB_ECHO_RULES = "lab:echo-rules"
    LAB_ECHO_START = "lab:echo-start"


class Button(Enum):
    """Все кнопки бота: (текст, сигнал из Cb, стиль)."""

    PROV_LAB = ("🧠 Провокативные игры", Cb.MENU_PROV_LAB, "success")
    TRUTH_OR_FALSE = ("✅❌ Правда или ложь", Cb.MENU_TRUTH, "danger")
    THIRD_GAME = ("Третья игра", Cb.MENU_THIRD, "danger")
    BACK_TO_MAIN = ("⬅️ Главное меню", Cb.MENU_MAIN, "primary")

    LAB_COURAGE = ("🔥 Тренажёр смелости", Cb.LAB_COURAGE, "danger")
    LAB_PUZZLE = ("🧩 Психологический пазл", Cb.LAB_PUZZLE, "danger")
    LAB_ECHO = ("🪞 Эхо-механизм", Cb.LAB_ECHO, "success")

    LAB_ECHO_RULES = ("Правила игры", Cb.LAB_ECHO_RULES, None)
    LAB_ECHO_START = ("Сгенерировать высказывания", Cb.LAB_ECHO_START, None)
    LAB_ECHO_NEXT = ("➡️ Следующий кейс", Cb.LAB_ECHO_START, "success")

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def _build_menu(
    *buttons: Button, sizes: tuple[int, ...] = (1,)
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in buttons:
        _add_button(builder, item)
    builder.adjust(*sizes)
    return builder.as_markup()


def _add_button(builder: InlineKeyboardBuilder, item: Button) -> None:
    """Добавляет одну кнопку из Enum Button со всеми её настройками."""
    builder.button(
        text=item.text,
        callback_data=item.cb,
        style=item.style,
    )


# Клавиатура с 4 вариантами механизма + кнопка выхода
def add_number_buttons(
    builder: InlineKeyboardBuilder,
    count: int,
    callback_factory: type[CallbackData],
) -> None:
    """Добавляет кнопки-номера 1..count для любой игры."""
    for index in range(count):
        builder.button(
            text=str(index + 1),
            callback_data=callback_factory(choice=index).pack(),
        )


# ⬅️ Главное меню
def main_menu_keyboard() -> InlineKeyboardMarkup:
    return _build_menu(Button.PROV_LAB, Button.TRUTH_OR_FALSE, Button.THIRD_GAME)


# Клавиатура после кнопки 🧠 Провокативная лаборатория
def lab_menu_prov_keyboard() -> InlineKeyboardMarkup:
    return _build_menu(
        Button.LAB_COURAGE,
        Button.LAB_PUZZLE,
        Button.LAB_ECHO,
        Button.BACK_TO_MAIN,
        sizes=(2, 1, 1),
    )


# Клавиатура для игры 🪞 Эхо-механизм
def lab_eho_keyboard() -> InlineKeyboardMarkup:
    return _build_menu(
        Button.LAB_ECHO_RULES,
        Button.LAB_ECHO_START,
        Button.BACK_TO_MAIN,
        sizes=(2, 1),
    )


# Правила для игры 🪞 Эхо-механизм
def lab_echo_rule() -> InlineKeyboardMarkup:
    return _build_menu(
        Button.LAB_ECHO_START,
        Button.BACK_TO_MAIN,
    )


def lab_echo_answer_keyboard(options: list[str]) -> InlineKeyboardMarkup:
    """Ряд цифр 1..N для «Эхо» + кнопки навигации из Enum."""
    builder = InlineKeyboardBuilder()
    add_number_buttons(builder, len(options), EchoCallback)
    _add_button(builder, Button.LAB_ECHO_NEXT)
    _add_button(builder, Button.BACK_TO_MAIN)
    builder.adjust(len(options), 2)
    return builder.as_markup()


# Клавиатура после ответа в игру 🪞 Эхо: сыграть ещё раунд или вернуться в меню
def echo_after_answer_keyboard() -> InlineKeyboardMarkup:
    return _build_menu(Button.LAB_ECHO_NEXT, Button.BACK_TO_MAIN)
