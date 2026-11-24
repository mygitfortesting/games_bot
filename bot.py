"""Точка входа: запуск бота и хендлеры главного меню."""

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable

from aiogram import Bot, Dispatcher, F, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiohttp import web
from dotenv import load_dotenv

from common_keyboards import (
    BOT_COMMANDS,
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
from games.mozgoboynya.handler import mozg_router
from games.riddle.handler import riddle_router
from games.riddle.keyboards import riddle_menu_kb
from games.truth.handler import truth_router
from games.truth.keyboards import truth_topics_keyboard
from services.analytics import TelegramLogMiddleware

# загружает переменные окружения из локального файла .env
# в системное окружение процесса (os.environ).
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")

dp = Dispatcher()
# Тихая лента событий: middleware на уровне апдейтов видит каждое обновление
# (outer_middleware срабатывает до фильтров) и фоново пишет его в приватный
# Telegram-канал. Без переменной окружения LOG_CHAT_ID работает в тихом режиме.
log_middleware = TelegramLogMiddleware()
dp.update.outer_middleware(log_middleware)

# Понятный игроку текст, если сервер ИИ перегружен и все модели из цепочки упали.
AI_OVERLOAD_TEXT = (
    "⏳ Нейросеть сейчас перегружена — нажми кнопку ещё раз через пару секунд!"
)


@dp.errors()
async def on_ai_overload(event: types.ErrorEvent) -> bool:
    """Глобальный обработчик ошибок: не даём боту молча виснуть.

    Если все модели из цепочки оказались перегружены и ошибка дошла наверх,
    честно сообщаем игроку, что можно просто повторить действие.
    """
    error = event.exception
    logging.getLogger(__name__).warning("Ошибка обработки апдейта: %r", error)
    update = event.update
    # Сообщение, в ответ на которое можно написать (нажатие кнопки или текст).
    message = update.message or (
        update.callback_query.message
        if update.callback_query is not None
        and isinstance(update.callback_query.message, types.Message)
        else None
    )
    if message is not None:
        with contextlib.suppress(TelegramBadRequest):
            await message.answer(AI_OVERLOAD_TEXT)
    # Страховка: ошибка могла случиться в хендлере текстового ответа. Тогда
    # отправляем сообщение прямо в чат — игрок точно увидит ответ.
    with contextlib.suppress(Exception):
        message_chat = update.message.chat if update.message is not None else None
        chat_id: int | None = message_chat.id if message_chat is not None else None
        if chat_id is None and update.callback_query is not None:
            chat_id = update.callback_query.from_user.id
        bot = update.bot
        if chat_id is not None and isinstance(bot, Bot):
            await bot.send_message(chat_id, AI_OVERLOAD_TEXT)
    # True — ошибка обработана, aiogram не поднимает её в polling.
    return True


# Роутеры игр подключаем ДО хендлеров ниже: порядок регистрации = порядок фильтрации.
dp.include_router(echo_router)
dp.include_router(courage_router)
dp.include_router(truth_router)
dp.include_router(riddle_router)
dp.include_router(fort_router)
dp.include_router(mozg_router)

# Конфигурация экранов, открываемых по callback: callback_data → (текст, фабрика клавиатуры).
MENU_SCREENS: dict[MainCb, tuple[str, Callable[[], types.InlineKeyboardMarkup]]] = {
    MainCb.MENU_PROV_LAB: (
        "🧠 <b>Провокативная лаборатория</b>\n\nВыбери режим тренировки:",
        lab_menu_prov_keyboard,
    ),
    MainCb.MENU_LOGIC_LAB: (
        "🧩 <b>Логические игры</b>\n\nВыбери игру:",
        lab_menu_logic_keyboard,
    ),
    MainCb.LAB_ECHO: ("🪞 Игра <b>Эхо</b>:", lab_eho_keyboard),
    MainCb.LAB_COURAGE: (
        "🥷 Игра <b>Тренажер смелости</b>:",
        courage_menu_kb,
    ),
    MainCb.MENU_TRUTH: (
        "✅❌ <b>Правда или ложь</b>\n\nВыбери тему викторины:",
        truth_topics_keyboard,
    ),
    MainCb.MENU_RIDDLE: (
        "🕵️ <b>Детективная логика</b>\n\n"
        "Тебя ждут запутанные детективные и логические дела. "
        "Разгадай тайну своими силами без единой подсказки!",
        riddle_menu_kb,
    ),
    MainCb.LAB_FORT: ("🗝 <b>Загадки Старца Фура!</b>\n\n", fort_menu_kb),
}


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


async def _send_section(
    message: types.Message,
    state: FSMContext,
    text: str,
    keyboard_factory: Callable[[], types.InlineKeyboardMarkup],
) -> None:
    """Сбрасывает FSM и отправляет экран раздела с клавиатурой."""
    await state.clear()
    await message.answer(
        text,
        reply_markup=keyboard_factory(),
        parse_mode="HTML",
    )


@dp.message(Command("prov"))
async def cmd_prov(message: types.Message, state: FSMContext) -> None:
    """Команда /prov: открывает раздел провокативных игр."""
    await _send_section(
        message,
        state,
        "🧠 <b>Провокативные игры</b>\n\nВыбери режим тренировки:",
        lab_menu_prov_keyboard,
    )


@dp.message(Command("logic"))
async def cmd_logic(message: types.Message, state: FSMContext) -> None:
    """Команда /logic: открывает раздел логических игр."""
    await _send_section(
        message,
        state,
        "🧩 <b>Логические игры</b>\n\nВыбери игру:",
        lab_menu_logic_keyboard,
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
        "в духе «Форт Боярд» без единой подсказки.\n\n"
        "🧠 <b>Мозгобойня</b> — паб-квиз на эрудицию, скрытые связи, "
        "«чёрный ящик» и нестандартную логику без единого намёка."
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
        try:
            await callback.message.edit_text(
                "Выбери режим игры:",
                reply_markup=main_menu_keyboard(),
            )
        except TelegramBadRequest:
            # Сообщение устарело или не редактируется — отправляем новое.
            await callback.message.answer(
                "Выбери режим игры:",
                reply_markup=main_menu_keyboard(),
            )


@dp.callback_query(F.data.in_(MENU_SCREENS))
async def open_menu_screen(callback: types.CallbackQuery) -> None:
    """Открывает экран раздела/игры по конфигурации MENU_SCREENS."""
    if callback.data is None:
        return
    text, keyboard_factory = MENU_SCREENS[MainCb(callback.data)]
    await callback.answer()
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            text,
            reply_markup=keyboard_factory(),
            parse_mode="HTML",
        )


async def set_main_menu(bot: Bot) -> None:
    """Устанавливает командное меню бота (кнопка Menu в интерфейсе Telegram).

    Список команд берётся из общей константы ``BOT_COMMANDS``: её же
    использует лента событий для расшифровки команд в логах.
    """
    commands = [spec.to_bot_command() for spec in BOT_COMMANDS]
    await bot.set_my_commands(commands)


async def main() -> None:
    """Запускает бота: меню команд, healthcheck-сервер и polling Telegram.

    Без ``BOT_TOKEN`` запуск невозможен, поэтому сразу бросаем понятный RuntimeError.
    """
    if not TOKEN:
        raise RuntimeError("Не задана переменная окружения BOT_TOKEN")
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=TOKEN)
    await set_main_menu(bot)
    # Живой дашборд: сам отправит и закрепит сообщение со статистикой в лог-канале
    # (если LOG_CHAT_ID задан и STATS_MSG_ID ещё не указан в окружении).
    await log_middleware.init_dashboard(bot)
    runner = await _start_web_server()
    try:
        await dp.start_polling(bot, drop_pending_updates=True)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
