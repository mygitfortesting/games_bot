"""Клавиатуры и сигналы для игры «🧠 Мозгобойня»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import RULES_BUTTON_TEXT, MainButton, MainCb, build_menu


class MozgCb(StrEnum):
    """Сигналы callback_data игры «Мозгобойня»."""

    START = "mozg:start"
    RULES = "mozg:rules"
    GIVE_UP = "mozg:give_up"


class MozgButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Запустить раунд", MozgCb.START, None)
    RULES = (RULES_BUTTON_TEXT, MozgCb.RULES, None)
    GIVE_UP = ("🏳️ Я сдаюсь", MozgCb.GIVE_UP, "danger")
    # Внутренние окна игры ведут в меню самой игры, а не в главное меню.
    BACK = ("⬅️ К меню игры", MainCb.LAB_MOZG, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def mozg_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Мозгобойня»: старт, правила и логические игры."""
    return build_menu(
        MozgButton.START,
        MozgButton.RULES,
        MainButton.BACK_TO_LOGIC,
        sizes=(2, 1),
    )


def mozg_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: запуск раунда и возврат в меню игры."""
    return build_menu(
        MozgButton.START,
        MozgButton.BACK,
        sizes=(1, 1),
    )


def mozg_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время раунда: сдаться или уйти в меню игры."""
    return build_menu(
        MozgButton.GIVE_UP,
        MozgButton.BACK,
        sizes=(1, 1),
    )


def mozg_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после победы или сдачи: новый вопрос или меню игры."""
    return build_menu(
        MozgButton.START,
        MozgButton.BACK,
        sizes=(1, 1),
    )
