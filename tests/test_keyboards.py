"""Тесты общих клавиатур меню и кнопок-номеров «Эха»."""

from conftest import callbacks_of, texts_of

from common_keyboards import (
    RULES_BUTTON_TEXT,
    MainButton,
    MainCb,
    it_menu_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
    rules_button,
)
from games.courage.keyboards import (
    CourageButton,
    CourageCb,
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
from games.fort.keyboards import FortButton, FortCb, fort_menu_kb
from games.mozgoboynya.keyboards import MozgButton, MozgCb, mozg_menu_kb
from games.riddle.keyboards import RiddleButton, RiddleCb, riddle_menu_kb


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


# Кнопка правил объявлена в каждом модуле игры через общий RULES_BUTTON_TEXT.
RULES_BUTTONS: tuple[tuple[object, str], ...] = (
    (CourageButton.RULES, CourageCb.RULES),
    (EchoButton.RULES, EchoCb.RULES),
    (FortButton.RULES, FortCb.RULES),
    (MozgButton.RULES, MozgCb.RULES),
    (RiddleButton.RULES, RiddleCb.RULES),
)


def test_rules_button_uses_shared_text() -> None:
    """Все игры берут подпись правил из RULES_BUTTON_TEXT, а не хардкодят её."""
    assert RULES_BUTTON_TEXT == "🧭 Правила"
    for button, signal in RULES_BUTTONS:
        assert button.text == RULES_BUTTON_TEXT
        assert button.cb == signal
    # Фабрика обёртки возвращает ту же подпись и сигнал.
    spec = rules_button(EchoCb.RULES)
    assert (spec.text, spec.cb, spec.style) == (RULES_BUTTON_TEXT, EchoCb.RULES, None)


def test_rules_buttons_have_no_local_text_variants() -> None:
    """Старые локальные подписи («Правила игры», «📜 Правила игры») не вернулись."""
    for markup in (
        courage_menu_kb(),
        lab_eho_keyboard(),
        fort_menu_kb(),
        mozg_menu_kb(),
        riddle_menu_kb(),
    ):
        labels = texts_of(markup)
        assert RULES_BUTTON_TEXT in labels
        assert "Правила игры" not in labels
        assert "📜 Правила игры" not in labels
