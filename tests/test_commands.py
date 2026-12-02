"""Тесты системного меню Telegram-команд и команд разделов."""

from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, types
from conftest import FakeMessage, callbacks_of

from bot import cmd_help, cmd_it, cmd_logic, cmd_prov, set_main_menu
from common_keyboards import (
    BOT_COMMANDS,
    MainCb,
    lab_menu_logic_keyboard,
    lab_menu_prov_keyboard,
)


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет types.Message на FakeMessage."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_state() -> AsyncMock:
    """Создаёт мок FSMContext для проверки сброса состояния."""
    state = AsyncMock()
    state.clear.side_effect = AsyncMock(return_value=None)
    return state


async def test_set_main_menu_registers_all_commands() -> None:
    """Меню Telegram собирается из общих BOT_COMMANDS: команда и подпись совпадают."""
    bot = AsyncMock(spec=Bot)

    await set_main_menu(bot)

    bot.set_my_commands.assert_awaited_once()
    commands: list[types.BotCommand] = bot.set_my_commands.await_args[0][0]
    assert [(cmd.command, cmd.description) for cmd in commands] == [
        (spec.command, spec.menu_text) for spec in BOT_COMMANDS
    ]


@pytest.mark.parametrize(
    ("handler", "expected_callbacks"),
    [
        (
            cmd_prov,
            {
                MainCb.LAB_DEVIL,
                MainCb.LAB_MANIPULATION,
                MainCb.LAB_COURAGE,
                MainCb.LAB_ECHO,
                MainCb.MENU_MAIN,
            },
        ),
        (
            cmd_logic,
            {
                MainCb.MENU_RIDDLE,
                MainCb.LAB_FORT,
                MainCb.LAB_MOZG,
                MainCb.MENU_TRUTH,
                MainCb.MENU_MAIN,
            },
        ),
        (cmd_it, {MainCb.IT_QA_KB, MainCb.IT_SQL, MainCb.MENU_MAIN}),
    ],
)
async def test_section_commands_clear_state_and_open_own_section(
    handler: object, expected_callbacks: set[str]
) -> None:
    """Команды разделов сбрасывают FSM и открывают меню своего раздела."""
    message = FakeMessage()
    state = make_state()

    await handler(message, state)  # type: ignore[operator]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    markups = callbacks_of(message.answer_markups[0])
    # Ровно свой раздел: игры и общий возврат в главное меню.
    assert markups == expected_callbacks


async def test_cmd_help() -> None:
    """Команда /help присылает краткую справку по всем играм бота."""
    message = FakeMessage()

    await cmd_help(message)  # type: ignore[arg-type]

    assert len(message.answers) == 1
    text = message.answers[0]
    assert "Адвокат дьявола" in text
    assert "Эхо-механизм" in text
    assert "Тренажёр смелости" in text
    assert "Детектор манипуляций" in text
    assert "Правда или ложь" in text
    assert "Детективная логика" in text
    assert "Загадки Старца Фура" in text
    assert MainCb.MENU_MAIN in callbacks_of(message.answer_markups[0])


def test_section_keyboards_contain_their_games_and_back_button() -> None:
    """Клавиатуры разделов: игры раздела + главное меню."""
    assert callbacks_of(lab_menu_logic_keyboard()) == {
        MainCb.MENU_RIDDLE,
        MainCb.LAB_FORT,
        MainCb.LAB_MOZG,
        MainCb.MENU_TRUTH,
        MainCb.MENU_MAIN,
    }
    assert callbacks_of(lab_menu_prov_keyboard()) == {
        MainCb.LAB_DEVIL,
        MainCb.LAB_MANIPULATION,
        MainCb.LAB_COURAGE,
        MainCb.LAB_ECHO,
        MainCb.MENU_MAIN,
    }
