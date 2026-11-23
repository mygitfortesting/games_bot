import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from dotenv import load_dotenv

from handlers.echo_handler import echo_router
from keyboards import (
    Cb,
    lab_eho_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)

# загружает переменные окружения из локального файла .env
# в системное окружение процесса (os.environ).
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")

dp = Dispatcher()
dp.include_router(echo_router)

# • dp.message — ящик для входящих сообщений (текст, фото, стикеры, команды).
# • dp.callback_query — ящик для нажатий на инлайн-кнопки.
# • dp.edited_message — ящик для отредактированных сообщений.


# message.answer(...)	Отправляет новое сообщение вниз чата.
# callback.message.edit_text(...)
# Перезаписывает текст и кнопки уже существующего сообщения, на котором нажали кнопку.


# CommandStart готовый встроенный фильтр, который ловит только /start
@dp.message(CommandStart())
async def bot_start(message: types.Message) -> None:
    user_name = message.from_user.first_name if message.from_user else "друг"
    await message.answer(
        f"Привет, {user_name}! Выбери режим игры:",
        reply_markup=main_menu_keyboard(),
    )


# Возврат в главное меню по кнопке "⬅️ Главное меню"
@dp.callback_query(F.data == Cb.MENU_MAIN)
async def back_to_main_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.edit_text(
            "Выбери режим игры:",
            reply_markup=main_menu_keyboard(),
        )


# Вход в провокативные игры
@dp.callback_query(F.data == Cb.MENU_PROV_LAB)
async def open_prov_lab_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🧠 <b>Провокативная лаборатория</b>\n\nВыбери режим тренировки:",
            reply_markup=lab_menu_prov_keyboard(),
            parse_mode="HTML",
        )


# Вход в игру "ЭХО"
@dp.callback_query(F.data == Cb.LAB_ECHO)
async def open_eho_menu(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            "🪞 Игра <b>Эхо</b>:",
            reply_markup=lab_eho_keyboard(),
            parse_mode="HTML",
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=TOKEN)
    await dp.start_polling(bot)  # запускает бесконечный опрос серверов Telegram


if __name__ == "__main__":
    asyncio.run(main())
