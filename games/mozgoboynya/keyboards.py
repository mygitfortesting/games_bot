"""Клавиатуры и сигналы для игры «🧠 Мозгобойня»."""

from enum import Enum, StrEnum

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import RULES_BUTTON_TEXT, MainButton, build_menu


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
    NEXT = ("➡️ Следующий вопрос", MozgCb.START, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def mozg_menu_kb() -> InlineKeyboardMarkup:
    """Стартовое меню игры «Мозгобойня»: старт, правила и главное меню."""
    return build_menu(
        MozgButton.START,
        MozgButton.RULES,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 1),
    )


def mozg_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: запуск раунда и возврат в меню."""
    return build_menu(
        MozgButton.START,
        MainButton.BACK_TO_MAIN,
        sizes=(1, 1),
    )


def mozg_solving_kb() -> InlineKeyboardMarkup:
    """Клавиатура во время раунда: сдаться или уйти в главное меню."""
    return build_menu(
        MozgButton.GIVE_UP,
        MainButton.BACK_TO_MAIN,
        sizes=(1, 1),
    )


def mozg_finished_kb() -> InlineKeyboardMarkup:
    """Клавиатура после победы или сдачи: следующий вопрос или в меню."""
    return build_menu(
        MozgButton.NEXT,
        MainButton.BACK_TO_MAIN,
        sizes=(1, 1),
    )
