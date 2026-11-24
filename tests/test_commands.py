"""Тесты системного меню Telegram-команд (/start, /prov, /logic, /help)."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, types

from bot import cmd_help, cmd_it, cmd_logic, cmd_prov, set_main_menu
from common_keyboards import MainCb, lab_menu_logic_keyboard


class FakeMessage:
    """Фейковый объект Message для тестов команд без сети."""

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.answers: list[str] = []
        self.markups: list[types.InlineKeyboardMarkup | None] = []

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        self.answers.append(text)
        self.markups.append(reply_markup)
        return self


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет types.Message на FakeMessage."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_state(initial_state: str | None = None) -> AsyncMock:
    """Создаёт мок FSMContext для проверки сброса состояния."""
    state = AsyncMock()
    current_state = initial_state

    async def clear() -> None:
        nonlocal current_state
        current_state = None

    state.clear.side_effect = clear
    return state


def get_callback_data(markup: types.InlineKeyboardMarkup) -> list[str]:
    """Извлекает список всех callback_data из клавиатуры."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


async def test_set_main_menu() -> None:
    """Проверяет регистрацию 5 команд в меню Telegram."""
    bot = AsyncMock(spec=Bot)
    await set_main_menu(bot)

    bot.set_my_commands.assert_awaited_once()
    commands: list[types.BotCommand] = bot.set_my_commands.await_args[0][0]

    assert len(commands) == 5
    cmd_map = {cmd.command: cmd.description for cmd in commands}
    assert "start" in cmd_map
    assert "prov" in cmd_map
    assert "logic" in cmd_map
    assert "it" in cmd_map
    assert "help" in cmd_map
    assert "Главное меню" in cmd_map["start"]
    assert "Провокативные игры" in cmd_map["prov"]
    assert "Логические игры" in cmd_map["logic"]
    assert "IT-игры" in cmd_map["it"]
    assert "Справка" in cmd_map["help"]


async def test_cmd_prov() -> None:
    """Команда /prov сбрасывает FSM и открывает меню провокативных игр."""
    message = FakeMessage("/prov")
    state = make_state(initial_state="in_game")

    await cmd_prov(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert "ПРОВОКАТИВНЫЕ ИГРЫ" in message.answers[0]

    markup = message.markups[0]
    assert markup is not None
    callbacks = get_callback_data(markup)
    assert MainCb.LAB_ECHO in callbacks
    assert MainCb.LAB_COURAGE in callbacks
    assert MainCb.MENU_MAIN in callbacks


async def test_cmd_logic() -> None:
    """Команда /logic сбрасывает FSM и открывает меню логических игр."""
    message = FakeMessage("/logic")
    state = make_state(initial_state="in_game")

    await cmd_logic(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert "ЛОГИЧЕСКИЕ ИГРЫ" in message.answers[0]

    markup = message.markups[0]
    assert markup is not None
    callbacks = get_callback_data(markup)
    assert MainCb.MENU_TRUTH in callbacks
    assert MainCb.MENU_RIDDLE in callbacks
    assert MainCb.LAB_FORT in callbacks
    assert MainCb.MENU_MAIN in callbacks


async def test_cmd_it() -> None:
    """Команда /it сбрасывает FSM и открывает меню IT-игр."""
    message = FakeMessage("/it")
    state = make_state(initial_state="in_game")

    await cmd_it(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert "IT-ИГРЫ" in message.answers[0]

    markup = message.markups[0]
    assert markup is not None
    callbacks = get_callback_data(markup)
    assert MainCb.IT_QA_KB in callbacks
    assert MainCb.MENU_MAIN in callbacks


async def test_cmd_help() -> None:
    """Команда /help присылает краткую справку по всем играм бота."""
    message = FakeMessage("/help")

    await cmd_help(message)  # type: ignore[arg-type]

    assert len(message.answers) == 1
    text = message.answers[0]
    assert "Эхо-механизм" in text
    assert "Тренажёр смелости" in text
    assert "Правда или ложь" in text
    assert "Детективная логика" in text
    assert "Загадки Старца Фура" in text

    markup = message.markups[0]
    assert markup is not None
    callbacks = get_callback_data(markup)
    assert MainCb.MENU_MAIN in callbacks


def test_lab_menu_logic_keyboard() -> None:
    """Клавиатура раздела логических игр: 3 игры + главное меню."""
    markup = lab_menu_logic_keyboard()
    callbacks = get_callback_data(markup)
    assert callbacks == [
        MainCb.MENU_RIDDLE,
        MainCb.LAB_FORT,
        MainCb.LAB_MOZG,
        MainCb.MENU_TRUTH,
        MainCb.MENU_MAIN,
    ]
