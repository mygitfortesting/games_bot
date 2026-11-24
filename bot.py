"""Точка входа: запуск бота и хендлеры главного меню."""

import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiohttp import web
from dotenv import load_dotenv

from common_keyboards import (
    MainButton,
    MainCb,
    build_menu,
    lab_menu_logic_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)
from games.courage.handler import courage_router
from games.courage.keyboards import courage_menu_kb
from games.echo.handler import echo_router
from games.echo.keyboards import lab_eho_keyboard
from games.fort.handler import fort_router
from games.fort.keyboards import fort_menu_kb
from games.riddle.handler import riddle_router
from games.riddle.keyboards import riddle_menu_kb
from games.truth.handler import truth_router
from games.truth.keyboards import truth_topics_keyboard

# загружает переменные окружения из локального файла .env
# в системное окружение процесса (os.environ).
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")

dp = Dispatcher()
# Роутеры игр подключаем ДО хендлеров ниже: порядок регистрации = порядок фильтрации.
dp.include_router(echo_router)
dp.include_router(courage_router)
dp.include_router(truth_router)
dp.include_router(riddle_router)
dp.include_router(fort_router)


async def _healthcheck(_request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def _start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", _healthcheck)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    return runner


# CommandStart — готовый встроенный фильтр, который ловит только /start.
# При старте очищаем FSM: предыдущие игры не должны «висеть» в состоянии ожидания.
@dp.message(CommandStart())
async def bot_start(message: types.Message, state: FSMContext) -> None:
    await state.clear()
    user_name = message.from_user.first_name if message.from_user else "друг"
    await message.answer(
        f"Привет, {user_name}! Выбери режим игры:",
        reply_markup=main_menu_keyboard(),
    )


@dp.message(Command("prov"))
async def cmd_prov(message: types.Message, state: FSMContext) -> None:
    """Команда /prov: открывает раздел провокативных игр."""
    await state.clear()
    await message.answer(
        "🧠 <b>Провокативные игры</b>\n\nВыбери режим тренировки:",
        reply_markup=lab_menu_prov_keyboard(),
        parse_mode="HTML",
    )


@dp.message(Command("logic"))
async def cmd_logic(message: types.Message, state: FSMContext) -> None:
    """Команда /logic: открывает раздел логических игр."""
    await state.clear()
    await message.answer(
        "🧩 <b>Логические игры</b>\n\nВыбери игру:",
        reply_markup=lab_menu_logic_keyboard(),
        parse_mode="HTML",
    )


@dp.message(Command("help"))
async def cmd_help(message: types.Message) -> None:
    """Команда /help: краткая справка по всем играм бота."""
    help_text = (
        "ℹ️ <b>Справка по играм бота</b>\n\n"
        "🪞 <b>Эхо-механизм</b> — угадай общий психологический паттерн "
        "в 4 репликах персонажа.\n\n"
        "🥷 <b>Тренажёр смелости</b> — ответь клиенту провокативной фразой "
        "с учётом ограничения и получи разбор супервизора.\n\n"
        "✅❌ <b>Правда или ложь</b> — блиц-викторина с фактами и мифами "
        "по 16 темам.\n\n"
        "🕵️ <b>Детективная логика</b> — логические загадки без подсказок "
        "до точной разгадки.\n\n"
        "🗝 <b>Загадки Старца Фура</b> — атмосферные образные загадки "
        "в духе «Форт Боярд» без единой подсказки."
    )
    await message.answer(
        help_text,
        reply_markup=build_menu(MainButton.BACK_TO_MAIN),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == MainCb.MENU_MAIN)
async def back_to_main_menu(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.edit_text(
            "Выбери режим игры:",
            reply_markup=main_menu_keyboard(),
        )


@dp.callback_query(F.data == MainCb.MENU_PROV_LAB)
async def open_prov_lab_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🧠 <b>Провокативная лаборатория</b>\n\nВыбери режим тренировки:",
            reply_markup=lab_menu_prov_keyboard(),
            parse_mode="HTML",
        )


@dp.callback_query(F.data == MainCb.LAB_ECHO)
async def open_eho_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🪞 Игра <b>Эхо</b>:",
            reply_markup=lab_eho_keyboard(),
            parse_mode="HTML",
        )


@dp.callback_query(F.data == MainCb.LAB_COURAGE)
async def open_courage_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🥷 Игра <b>Тренажер смелости</b>:",
            reply_markup=courage_menu_kb(),
            parse_mode="HTML",
        )


@dp.callback_query(F.data == MainCb.MENU_TRUTH)
async def open_truth_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "✅❌ <b>Правда или ложь</b>\n\nВыбери тему викторины:",
            reply_markup=truth_topics_keyboard(),
            parse_mode="HTML",
        )


@dp.callback_query(F.data == MainCb.MENU_RIDDLE)
async def open_riddle_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🕵️ <b>Детективная логика</b>\n\n"
            "Тебя ждут запутанные детективные и логические дела. "
            "Разгадай тайну своими силами без единой подсказки!",
            reply_markup=riddle_menu_kb(),
            parse_mode="HTML",
        )


@dp.callback_query(F.data == MainCb.LAB_FORT)
async def open_fort_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🗝 <b>Загадки Старца Фура!</b>\n\n",
            reply_markup=fort_menu_kb(),
            parse_mode="HTML",
        )


async def set_main_menu(bot: Bot) -> None:
    """Устанавливает командное меню бота (кнопка Menu в интерфейсе Telegram)."""
    commands = [
        types.BotCommand(command="start", description="🏠 Главное меню"),
        types.BotCommand(command="prov", description="🧠 Провокативные игры"),
        types.BotCommand(command="logic", description="🧩 Логические игры"),
        types.BotCommand(command="help", description="ℹ️ Справка по играм"),
    ]
    await bot.set_my_commands(commands)


@dp.callback_query(F.data == MainCb.MENU_LOGIC_LAB)
async def open_logic_lab_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.edit_text(
            "🧩 <b>Логические игры</b>\n\nВыбери игру:",
            reply_markup=lab_menu_logic_keyboard(),
            parse_mode="HTML",
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=TOKEN)
    await set_main_menu(bot)
    runner = await _start_web_server()
    try:
        await dp.start_polling(bot, drop_pending_updates=True)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
