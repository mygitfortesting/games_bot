"""Тесты общих клавиатур меню и кнопок-номеров «Эха»."""

from conftest import callbacks_of

from common_keyboards import (
    MainButton,
    MainCb,
    it_menu_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)
from games.courage.keyboards import (
    CourageButton,
    courage_menu_kb,
    courage_round_kb,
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
    """Меню провокативной лаборатории: выход в игры раздела и главное меню."""
    assert callbacks_of(lab_menu_prov_keyboard()) == {
        MainButton.LAB_ECHO.cb,
        MainButton.LAB_COURAGE.cb,
        MainCb.MENU_MAIN,
    }
    # Кнопки игр возвращают в свой раздел, а не в главное меню.
    assert MainButton.BACK_TO_PROV.cb == MainCb.MENU_PROV_LAB
    assert MainButton.BACK_TO_LOGIC.cb == MainCb.MENU_LOGIC_LAB
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES


def test_it_menu_keyboard() -> None:
    """Меню IT-игр: QA и SQL в одном ряду, затем выход в главное меню."""
    assert callbacks_of(it_menu_keyboard()) == {
        MainCb.IT_QA_KB,
        MainCb.IT_SQL,
        MainCb.MENU_MAIN,
    }
    rows = [
        [button.text for button in row] for row in it_menu_keyboard().inline_keyboard
    ]
    assert rows == [
        [MainButton.QA_KB.text, MainButton.IT_SQL.text],
        [MainButton.BACK_TO_MAIN.text],
    ]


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
    assert callbacks_of(courage_round_kb()) == {
        CourageButton.START.cb,
        CourageButton.BACK.cb,
    }
