"""Тесты клавиатур: сборка меню и упаковка CallbackData."""

from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainCb, lab_menu_prov_keyboard, main_menu_keyboard
from games.courage.keyboards import CourageCb, courage_menu_kb, courage_rule_kb
from games.echo.keyboards import (
    EchoCallback,
    EchoCb,
    echo_after_answer_keyboard,
    lab_echo_answer_keyboard,
    lab_eho_keyboard,
)


def get_callback_data(markup: InlineKeyboardMarkup) -> list[str]:
    """Достаёт все callback_data из клавиатуры (callback_data обязана быть строкой)."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


def test_main_menu_keyboard() -> None:
    """Главное меню: три категории игр."""
    markup = main_menu_keyboard()
    assert len(markup.inline_keyboard) == 3
    assert get_callback_data(markup) == [
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    ]


def test_lab_menu_prov_keyboard_layout() -> None:
    """Меню лаборатории: две явные игры + назад, раскладка 2/1 (3 кнопки)."""
    markup = lab_menu_prov_keyboard()
    assert get_callback_data(markup) == [
        MainCb.LAB_ECHO,
        MainCb.LAB_COURAGE,
        MainCb.MENU_MAIN,
    ]
    assert [len(row) for row in markup.inline_keyboard] == [2, 1]


def test_echo_menu_keyboard() -> None:
    """Стартовое меню «Эхо» содержит кнопку старта с сигналом lab:echo-start."""
    markup = lab_eho_keyboard()
    assert EchoCb.START in get_callback_data(markup)


def test_echo_answer_keyboard_numbers() -> None:
    """Клавиатура ответов: по кнопке-цифре на каждый вариант + кнопки навигации."""
    options = ["a", "b", "c", "d"]
    markup = lab_echo_answer_keyboard(options)
    callbacks = get_callback_data(markup)
    assert len(callbacks) == len(options) + 2  # 4 цифры + NEXT + назад
    # Первые 4 кнопки распаковываются через фабрику EchoCallback.
    packed = EchoCallback(choice=2).pack()
    assert packed in callbacks


def test_echo_after_answer_keyboard() -> None:
    """После разбора: кнопки «ещё раунд» (тот же сигнал старта) и «в меню»."""
    markup = echo_after_answer_keyboard()
    assert get_callback_data(markup) == [EchoCb.START, MainCb.MENU_MAIN]


def test_courage_menu_keyboard() -> None:
    """Меню «Тренажёра смелости»: старт, правила и возврат в главное меню."""
    markup = courage_menu_kb()
    assert len(get_callback_data(markup)) == 3


def test_courage_rule_keyboard() -> None:
    """Экран правил: только старт и возврат назад."""
    markup = courage_rule_kb()
    assert get_callback_data(markup) == [
        CourageCb.START,
        MainCb.MENU_MAIN,
    ]
