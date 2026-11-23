"""Общие клавиатуры и кнопки главного меню."""

from collections.abc import Callable
from enum import Enum, StrEnum
from typing import Protocol

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


class ButtonSpec(Protocol):
    """Любой Enum кнопки с полями text, cb и style."""

    @property
    def text(self) -> str: ...
    @property
    def cb(self) -> str: ...
    @property
    def style(self) -> str | None: ...


# Все callback_data главного меню в одном месте.
# Кнопки меню: значение — кортеж (текст, callback_data, стиль).
# Поля text/cb/style назначаются в __init__, чтобы до них было удобно дотянуться.
class MainCb(StrEnum):
    MENU_MAIN = "menu:main"
    MENU_PROV_LAB = "menu:lab"
    MENU_LOGIC_LAB = "menu:logic"
    MENU_TRUTH = "menu:truth"
    MENU_RIDDLE = "menu:riddle"
    LAB_FORT = "lab:fort"
    LAB_ECHO = "lab:echo"
    LAB_COURAGE = "lab:courage"
    LAB_PUZZLE = "lab:puzzle"


# Кнопки меню: значение — кортеж (текст, callback_data, стиль).
# Поля text/cb/style назначаются в __init__, чтобы до них было удобно дотянуться.
class MainButton(Enum):
    PROV_LAB = ("🧠 Провокативные игры", MainCb.MENU_PROV_LAB, None)
    LOGIC_LAB = ("🧩 Логические игры", MainCb.MENU_LOGIC_LAB, None)
    TRUTH_OR_FALSE = ("✅❌ Правда или ложь", MainCb.MENU_TRUTH, None)
    RIDDLE = ("🕵️ Детективная логика", MainCb.MENU_RIDDLE, None)
    BACK_TO_MAIN = ("⬅️ Главное меню", MainCb.MENU_MAIN, "primary")

    LAB_ECHO = ("🪞 Эхо-механизм", MainCb.LAB_ECHO, None)
    LAB_COURAGE = ("🥷 Тренажёр смелости", MainCb.LAB_COURAGE, None)
    LAB_PUZZLE = ("🧩 Психологический пазл", MainCb.LAB_PUZZLE, None)
    LAB_FORT = ("🗝 Загадки Старца Фура", MainCb.LAB_FORT, "success")

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def add_button(builder: InlineKeyboardBuilder, item: ButtonSpec) -> None:
    """Добавляет одну кнопку Enum-спекификации в билдер."""
    builder.button(text=item.text, callback_data=item.cb, style=item.style)


def build_menu(
    *buttons: ButtonSpec, sizes: tuple[int, ...] = (1,)
) -> InlineKeyboardMarkup:
    """Собирает готовую клавиатуру из кнопок; sizes задаёт раскладку по строкам."""
    builder = InlineKeyboardBuilder()
    for item in buttons:
        add_button(builder, item)
    builder.adjust(*sizes)
    return builder.as_markup()


def add_number_buttons(
    builder: InlineKeyboardBuilder,
    count: int,
    callback_factory: Callable[..., CallbackData],
) -> None:
    """Добавляет кнопки-номера 1..count для любой игры."""
    for index in range(count):
        builder.button(
            text=str(index + 1),
            callback_data=callback_factory(choice=index).pack(),
        )


# ⬅️ Главное меню
def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура главного меню бота."""
    return build_menu(
        MainButton.PROV_LAB,
        MainButton.LOGIC_LAB,
    )


# Клавиатура после кнопки 🧠 Провокативная лаборатория
def lab_menu_prov_keyboard() -> InlineKeyboardMarkup:
    """Меню «Провокативной лаборатории» со списком игр."""
    return build_menu(
        MainButton.LAB_ECHO,
        MainButton.LAB_COURAGE,
        MainButton.LAB_PUZZLE,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 1, 1),
    )


# Клавиатура раздела 🧩 Логические игры
def lab_menu_logic_keyboard() -> InlineKeyboardMarkup:
    """Меню логических игр со списком доступных викторин и загадок."""
    return build_menu(
        MainButton.TRUTH_OR_FALSE,
        MainButton.RIDDLE,
        MainButton.LAB_FORT,
        MainButton.BACK_TO_MAIN,
        sizes=(1, 1, 1, 1),
    )
