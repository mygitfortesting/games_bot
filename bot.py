"""Точка входа: запуск бота и хендлеры главного меню."""

import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from dotenv import load_dotenv

from common_keyboards import (
    MainCb,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)
from games.courage.handler import courage_router
from games.courage.keyboards import courage_menu_kb
from games.echo.handler import echo_router
from games.echo.keyboards import lab_eho_keyboard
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


async def main() -> None:
    """Собирает бота и запускает long polling."""
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=TOKEN)
    # drop_pending_updates: не обрабатываем накопившиеся апдейты прошлых запусков.
    await dp.start_polling(bot, drop_pending_updates=True)


if __name__ == "__main__":
    asyncio.run(main())
