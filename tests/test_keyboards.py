"""Тесты общих клавиатур меню и кнопок-номеров «Эха»."""

from conftest import callbacks_of

from common_keyboards import (
    MainButton,
    MainCb,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)
from games.courage.keyboards import (
    CourageButton,
    courage_menu_kb,
    courage_rule_kb,
)
from games.echo.keyboards import (
    EchoButton,
    EchoCallback,
    EchoCb,
    echo_after_answer_keyboard,
    lab_echo_answer_keyboard,
    lab_eho_keyboard,
)


def test_main_menu_keyboard() -> None:
    """Главное меню: ровно три категории игр."""
    expected = {
        MainButton.PROV_LAB.cb,
        MainButton.LOGIC_LAB.cb,
        MainButton.IT_GAMES.cb,
    }
    assert callbacks_of(main_menu_keyboard()) == expected
    assert expected == {
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    }


def test_lab_menu_prov_keyboard() -> None:
    """Меню провокативной лаборатории: две игры и выход в главное меню."""
    assert callbacks_of(lab_menu_prov_keyboard()) == {
        MainButton.LAB_ECHO.cb,
        MainButton.LAB_COURAGE.cb,
        MainCb.MENU_MAIN,
    }


def test_echo_keyboards() -> None:
    """Меню «Эхо» и клавиатура после разбора содержат нужные сигналы."""
    assert callbacks_of(lab_eho_keyboard()) == {
        EchoButton.RULES.cb,
        EchoButton.START.cb,
        MainCb.MENU_MAIN,
    }
    # «Следующий раунд» — тот же сигнал старта.
    assert callbacks_of(echo_after_answer_keyboard()) == {
        EchoCb.START,
        MainCb.MENU_MAIN,
    }


def test_echo_answer_keyboard_numbers() -> None:
    """Клавиатура ответов: кнопка-номер на каждый вариант + навигация."""
    options = ["a", "b", "c", "d"]
    callbacks = callbacks_of(lab_echo_answer_keyboard(options))

    numbers = {EchoCallback(choice=index).pack() for index in range(len(options))}
    assert callbacks == numbers | {EchoCb.START, MainCb.MENU_MAIN}


def test_courage_keyboards() -> None:
    """Меню и правила «Тренажёра смелости» предлагают старт и возврат в меню."""
    assert callbacks_of(courage_menu_kb()) == {
        CourageButton.START.cb,
        CourageButton.RULES.cb,
        MainCb.MENU_MAIN,
    }
    assert callbacks_of(courage_rule_kb()) == {
        CourageButton.START.cb,
        MainCb.MENU_MAIN,
    }
