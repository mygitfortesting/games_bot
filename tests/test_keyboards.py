"""Тесты общих клавиатур меню и кнопок-номеров «Эха»."""

from helpers import callbacks_of

from common_keyboards import (
    RULES_BUTTON_TEXT,
    ItLevelCallback,
    MainButton,
    MainCb,
    it_menu_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
    rules_button,
)
from games.ai_llm.keyboards import AiLlmButton, AiLlmCb
from games.common import ItLevel
from games.courage.keyboards import (
    CourageButton,
    CourageCb,
    courage_menu_kb,
    courage_round_kb,
)
from games.devils_advocate.keyboards import DevilButton
from games.echo.keyboards import (
    EchoButton,
    EchoCallback,
    EchoCb,
    echo_round_kb,
    lab_echo_answer_keyboard,
    lab_eho_keyboard,
)
from games.fort.keyboards import FortButton, FortCb
from games.git.keyboards import GitButton, GitCb
from games.linux.keyboards import LinuxButton
from games.manipulation.keyboards import ManipulationButton, ManipulationCb
from games.mozgoboynya.keyboards import MozgButton, MozgCb
from games.playwright.keyboards import PlaywrightButton, PlaywrightCb
from games.python.keyboards import PythonButton, PythonCb
from games.qa.keyboards import QaButton, QaCb
from games.riddle.keyboards import RiddleButton, RiddleCb
from games.sql.keyboards import SqlButton, SqlCb
from games.truth.keyboards import TruthButton

# Все Enum-кнопки игр: внутри каждого нет двух кнопок с одним callback_data.
GAME_BUTTON_ENUMS = (
    EchoButton,
    CourageButton,
    ManipulationButton,
    DevilButton,
    RiddleButton,
    FortButton,
    MozgButton,
    TruthButton,
    QaButton,
    PythonButton,
    SqlButton,
    PlaywrightButton,
    LinuxButton,
    GitButton,
    AiLlmButton,
)


def test_game_button_enums_have_no_duplicate_callbacks() -> None:
    """Внутри одного `*Button` нет двух кнопок с одинаковым `callback_data`."""
    for button_enum in GAME_BUTTON_ENUMS:
        callbacks = [button.cb for button in button_enum]
        assert len(callbacks) == len(set(callbacks)), button_enum.__name__


# Меню каждой игры возвращает в свой раздел, а не в главное меню — это
# закреплено в тестах test_echo_keyboards / test_courage_keyboards и в играх.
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
        MainButton.LAB_DEVIL.cb,
        MainButton.LAB_MANIPULATION.cb,
        MainButton.LAB_COURAGE.cb,
        MainButton.LAB_ECHO.cb,
        MainCb.MENU_MAIN,
    }
    # Кнопки игр возвращают в свой раздел, а не в главное меню.
    assert MainButton.BACK_TO_PROV.cb == MainCb.MENU_PROV_LAB
    assert MainButton.BACK_TO_LOGIC.cb == MainCb.MENU_LOGIC_LAB
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES


def test_it_menu_keyboard() -> None:
    """Меню IT-игр: семь тренажёров, ряд уровней и главное меню."""
    level_signals = {
        ItLevelCallback(level=level, scope="menu").pack() for level in ItLevel
    }
    assert callbacks_of(it_menu_keyboard()) == {
        MainCb.IT_QA_KB,
        MainCb.IT_SQL,
        MainCb.IT_PYTHON,
        MainCb.IT_PLAYWRIGHT,
        MainCb.IT_LINUX,
        MainCb.IT_GIT,
        MainCb.IT_AI_LLM,
        MainCb.MENU_MAIN,
        *level_signals,
    }


def test_it_menu_keyboard_marks_current_level() -> None:
    """Выбранный уровень помечен галочкой, остальные — обычной подписью."""
    markup = it_menu_keyboard(ItLevel.SENIOR)
    texts = {button.text for row in markup.inline_keyboard for button in row}

    assert "✅ 🔴 Senior" in texts
    assert "🟢 Junior" in texts
    assert "✅ 🟡 Middle" not in texts
    # Ряд уровней — три кнопки в ряд, а AI & LLM и остальные тренажёры —
    # сеткой 2 × 3 под ним.
    assert [len(row) for row in markup.inline_keyboard] == [1, 3, 2, 2, 2, 1]


def test_echo_keyboards() -> None:
    """Меню «Эхо» ведёт в раздел провакативных игр, разбор — в меню игры."""
    assert callbacks_of(lab_eho_keyboard()) == {
        EchoButton.RULES.cb,
        EchoButton.START.cb,
        MainCb.MENU_PROV_LAB,
    }
    # «Следующий раунд» — тот же сигнал старта.
    assert callbacks_of(echo_round_kb()) == {
        EchoCb.START,
        MainCb.LAB_ECHO,
    }


def test_echo_answer_keyboard_numbers() -> None:
    """Клавиатура ответов: кнопка-номер на каждый вариант + навигация."""
    options = ["a", "b", "c", "d"]
    callbacks = callbacks_of(lab_echo_answer_keyboard(options))

    numbers = {EchoCallback(choice=index).pack() for index in range(len(options))}
    assert callbacks == numbers | {EchoCb.START, MainCb.LAB_ECHO}


def test_courage_keyboards() -> None:
    """Меню «Тренажёра смелости» ведёт в раздел, раунд — в меню игры."""
    assert callbacks_of(courage_menu_kb()) == {
        CourageButton.START.cb,
        CourageButton.RULES.cb,
        MainCb.MENU_PROV_LAB,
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
    (QaButton.RULES, QaCb.RULES),
    (SqlButton.RULES, SqlCb.RULES),
    (PythonButton.RULES, PythonCb.RULES),
    (PlaywrightButton.RULES, PlaywrightCb.RULES),
    (GitButton.RULES, GitCb.RULES),
    (AiLlmButton.RULES, AiLlmCb.RULES),
)


def test_rules_button_uses_shared_text() -> None:
    """Все игры берут подпись правил из RULES_BUTTON_TEXT, а не хардкодят её."""
    assert RULES_BUTTON_TEXT == "🧭 Правила"
    for button, signal in RULES_BUTTONS:
        assert button.text == RULES_BUTTON_TEXT
        assert button.cb == signal
    # Фабрика обёртки возвращает ту же подпись и сигнал.
    spec = rules_button(ManipulationCb.RULES)
    expected = (RULES_BUTTON_TEXT, ManipulationCb.RULES, None)
    assert (spec.text, spec.cb, spec.style) == expected
