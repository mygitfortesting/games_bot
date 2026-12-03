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
    ItLevelCallback,
    MainButton,
    MainCb,
    build_menu,
    it_menu_keyboard,
    lab_menu_logic_keyboard,
    lab_menu_prov_keyboard,
    main_menu_keyboard,
)
from games.ai_llm.handler import ai_llm_router
from games.common import ItLevel, get_it_level, set_it_level
from games.courage.handler import courage_router
from games.courage.keyboards import courage_menu_kb
from games.devils_advocate.handler import devils_advocate_router
from games.devils_advocate.keyboards import devil_menu_kb
from games.echo.handler import echo_router
from games.echo.keyboards import lab_eho_keyboard
from games.fort.handler import fort_router
from games.fort.keyboards import fort_menu_kb
from games.git.handler import git_router
from games.linux.handler import linux_router
from games.manipulation.handler import manipulation_router
from games.manipulation.keyboards import manipulation_menu_kb
from games.mozgoboynya.handler import mozg_router
from games.playwright.handler import playwright_router
from games.python.handler import python_router
from games.qa.handler import qa_router
from games.riddle.handler import riddle_router
from games.riddle.keyboards import riddle_menu_kb
from games.sql.handler import sql_router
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

# Разделитель под заголовком меню: одинаковая длина даёт пузырям аккуратную ширину.
MENU_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"

MAIN_MENU_TEXT = f"<b>🎮 ИГРОВАЯ ЛАБОРАТОРИЯ</b>\n{MENU_DIVIDER}\nВыбери режим игры:"
PROV_MENU_TEXT = f"<b>🧠 ПРОВОКАТИВНЫЕ ИГРЫ</b>\n{MENU_DIVIDER}\nВыбери тренажёр:"
LOGIC_MENU_TEXT = f"<b>🧩 ЛОГИЧЕСКИЕ ИГРЫ</b>\n{MENU_DIVIDER}\nВыбери игру:"
IT_MENU_TEXT = f"<b>💻 IT-ИГРЫ</b>\n{MENU_DIVIDER}\nВыбери тренажёр:"
# Строка текущего уровня сложности под списком тренажёров IT-раздела.
IT_LEVEL_LINE = "🎯 Текущий уровень: {level_label}"


def it_menu_text(level: ItLevel) -> str:
    """Текст меню «💻 IT-игры» с выбранным уровнем сложности."""
    return f"{IT_MENU_TEXT}\n{IT_LEVEL_LINE.format(level_label=level.label)}"


ScreenTuple = tuple[str, types.InlineKeyboardMarkup]


def it_menu_screen(level: ItLevel) -> ScreenTuple:
    """Текст и клавиатура экрана «💻 IT-игры» для текущего уровня."""
    return it_menu_text(level), it_menu_keyboard(level)


def _screen_of(signal: MainCb) -> ScreenTuple:
    """Текст и готовая клавиатура статического экрана из ``MENU_SCREENS``."""
    screen = MENU_SCREENS[signal]
    if isinstance(screen, tuple):
        return screen
    return screen()


@dp.errors()
async def on_ai_overload(event: types.ErrorEvent) -> bool:
    """Глобальный обработчик ошибок: не даём боту молча виснуть.

    Это ЕДИНСТВЕННОЕ место, откуда пользователь получает сообщение об
    ошибке нейросети: локальные ``except`` в хендлерах его не дублируют.
    """
    error = event.exception
    logging.getLogger(__name__).warning("Ошибка обработки апдейта: %r", error)
    update = event.update

    # Отвечаем ровно один раз: в чат апдейта или напрямую пользователю.
    if update.message is not None:
        chat_id: int | None = update.message.chat.id
    elif update.callback_query is not None:
        chat_id = update.callback_query.from_user.id
    else:
        chat_id = None

    bot = update.bot
    if chat_id is not None and isinstance(bot, Bot):
        with contextlib.suppress(Exception):
            await bot.send_message(chat_id, AI_OVERLOAD_TEXT)
    # True — ошибка обработана, aiogram не поднимает её в polling.
    return True


# Роутеры игр подключаем ДО хендлеров ниже: порядок регистрации = порядок фильтрации.
dp.include_router(devils_advocate_router)
dp.include_router(echo_router)
dp.include_router(courage_router)
dp.include_router(manipulation_router)
dp.include_router(truth_router)
dp.include_router(riddle_router)
dp.include_router(fort_router)
dp.include_router(mozg_router)
dp.include_router(qa_router)
dp.include_router(sql_router)
dp.include_router(python_router)
dp.include_router(playwright_router)
dp.include_router(linux_router)
dp.include_router(git_router)
dp.include_router(ai_llm_router)

# Конфигурация экранов, открываемых по callback: callback_data → (текст, клавиатура).
# Меню «💻 IT-игры» зависит от уровня сложности из FSM, поэтому вместо пары
# хранится фабрика: ``open_menu_screen`` собирает экран по сохранённому уровню.
MENU_SCREENS: dict[MainCb, ScreenTuple | Callable[[], ScreenTuple]] = {
    MainCb.MENU_PROV_LAB: (
        PROV_MENU_TEXT,
        lab_menu_prov_keyboard(),
    ),
    MainCb.MENU_LOGIC_LAB: (
        LOGIC_MENU_TEXT,
        lab_menu_logic_keyboard(),
    ),
    MainCb.MENU_IT_GAMES: lambda: it_menu_screen(ItLevel.MIDDLE),
    # Python, Playwright, Linux, Git и AI & LLM открываются роутерами игр
    # (как QA и SQL): в MENU_SCREENS их нет.
    MainCb.LAB_DEVIL: (
        "🎭 Игра <b>Адвокат дьявола</b>.\n\nДля начала нажми «▶️ Начать».",
        devil_menu_kb(),
    ),
    MainCb.LAB_ECHO: ("🪞 Игра <b>Эхо</b>:", lab_eho_keyboard()),
    MainCb.LAB_COURAGE: (
        "🥷 Игра <b>Тренажёр смелости</b>:",
        courage_menu_kb(),
    ),
    MainCb.LAB_MANIPULATION: (
        "🧊 Игра <b>Детектор манипуляций</b>:\n\n"
        "Узнай приём манипулятора и потренируй экологичный ответ "
        "без вины, оправданий и агрессии.",
        manipulation_menu_kb(),
    ),
    MainCb.MENU_TRUTH: (
        "✅❌ <b>Правда или ложь</b>\n\nВыбери тему викторины:",
        truth_topics_keyboard(),
    ),
    MainCb.MENU_RIDDLE: (
        "🕵️ <b>Детективная логика</b>\n\n"
        "Тебя ждут запутанные детективные и логические дела. "
        "Разгадай тайну своими силами без единой подсказки!",
        riddle_menu_kb(),
    ),
    MainCb.LAB_FORT: ("🗝 <b>Загадки Старца Фура!</b>\n\n", fort_menu_kb()),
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
# Меню — точка входа в бота, поэтому именно здесь допустимо очищать FSM целиком;
# внутри игры история раундов обновляется точечно через ``state.update_data``.
@dp.message(CommandStart())
async def bot_start(message: types.Message, state: FSMContext) -> None:
    await state.clear()
    user_name = message.from_user.first_name if message.from_user else "друг"
    await message.answer(
        f"<b>👋 {user_name}</b>\n{MAIN_MENU_TEXT}",
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


async def _send_section(
    message: types.Message,
    state: FSMContext,
    text: str,
    reply_markup: types.InlineKeyboardMarkup,
) -> None:
    """Сбрасывает FSM и отправляет экран раздела с готовой клавиатурой."""
    await state.clear()
    await message.answer(
        text,
        reply_markup=reply_markup,
        parse_mode="HTML",
    )


@dp.message(Command("prov"))
async def cmd_prov(message: types.Message, state: FSMContext) -> None:
    """Команда /prov: открывает раздел провокативных игр."""
    await _send_section(
        message,
        state,
        PROV_MENU_TEXT,
        lab_menu_prov_keyboard(),
    )


@dp.message(Command("logic"))
async def cmd_logic(message: types.Message, state: FSMContext) -> None:
    """Команда /logic: открывает раздел логических игр."""
    await _send_section(
        message,
        state,
        LOGIC_MENU_TEXT,
        lab_menu_logic_keyboard(),
    )


@dp.message(Command("it"))
async def cmd_it(message: types.Message, state: FSMContext) -> None:
    """Команда /it: открывает раздел 💻 IT-игр со средним уровнем.

    FSM сбрасывается, поэтому раздел всегда стартует с уровня Middle.
    """
    await _send_section(
        message,
        state,
        it_menu_text(ItLevel.MIDDLE),
        it_menu_keyboard(ItLevel.MIDDLE),
    )


@dp.message(Command("help"))
async def cmd_help(message: types.Message) -> None:
    """Команда /help: краткая справка по всем играм бота."""
    help_text = (
        "ℹ️ <b>Справка по играм бота</b>\n\n"
        "🎭 <b>Адвокат дьявола</b> — защити убеждение за три раунда "
        "от холодного провокатора и получи разбор стойкости.\n\n"
        "🪞 <b>Эхо-механизм</b> — угадай общий психологический паттерн "
        "в 4 репликах персонажа.\n\n"
        "🥷 <b>Тренажёр смелости</b> — ответь клиенту провокативной фразой "
        "с учётом ограничения и получи разбор супервизора.\n\n"
        "🧊 <b>Детектор манипуляций</b> — распознай приём манипулятора "
        "и потренируй ответ, удерживающий границы.\n\n"
        "✅❌ <b>Правда или ложь</b> — блиц-викторина с фактами и мифами "
        "по 18 темам.\n\n"
        "🕵️ <b>Детективная логика</b> — логические загадки без подсказок "
        "до точной разгадки.\n\n"
        "🗝 <b>Загадки Старца Фура</b> — атмосферные образные загадки "
        "в духе «Форт Боярд» без единой подсказки.\n\n"
        "🧠 <b>Мозгобойня</b> — паб-квиз на эрудицию, скрытые связи, "
        "«чёрный ящик» и нестандартную логику без единого намёка.\n\n"
        "🐞 <b>QA по базе знаний</b> — вопросы с собеседования и кейсы "
        "по конспекту QA с разбором ответа под выбранный уровень сложности.\n\n"
        "🗄 <b>SQL-тренажёр</b> — практика PostgreSQL: написание запросов, "
        "поиск багов, предсказание результата и разбор краевых случаев.\n\n"
        "🐍 <b>Python-тренажёр</b> — практика Python 3.12: написание кода, "
        "поиск багов в листингах и предсказание результата с разбором.\n\n"
        "🎭 <b>Playwright-тренажёр</b> — UI-автотесты на Python: локаторы, "
        "ожидания, моки сети и POM с разбором эталона.\n\n"
        "🐧 <b>Linux-тренажёр</b> — командная строка: навигация, потоки, права, "
        "процессы, сеть и systemd с разбором эталона.\n\n"
        "🌿 <b>Git-тренажёр</b> — контроль версий: ветки, merge и rebase, "
        "откат, stash и reflog с разбором эталона.\n\n"
        "🤖 <b>AI & LLM тренажёр</b> — разработка и тестирование AI-фич: "
        "вопросы, поиск проблем в промптах и планы проверки с разбором."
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
                MAIN_MENU_TEXT,
                reply_markup=main_menu_keyboard(),
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            # Сообщение устарело или не редактируется — отправляем новое.
            await callback.message.answer(
                MAIN_MENU_TEXT,
                reply_markup=main_menu_keyboard(),
                parse_mode="HTML",
            )


@dp.callback_query(F.data.in_(MENU_SCREENS))
async def open_menu_screen(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает экран раздела/игры по конфигурации MENU_SCREENS.

    Статический экран берётся из конфигурации, а экран-фабрика (меню IT-игр)
    собирается по FSM: уровень сложности живёт там, а не в конфигурации.
    """
    if callback.data is None:
        return
    signal = MainCb(callback.data)
    await callback.answer()
    if signal == MainCb.MENU_IT_GAMES:
        text, markup = it_menu_screen(get_it_level(await state.get_data()))
    else:
        text, markup = _screen_of(signal)
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            text,
            reply_markup=markup,
            parse_mode="HTML",
        )


@dp.callback_query(ItLevelCallback.filter(F.scope == "menu"))
async def switch_it_level(
    callback: types.CallbackQuery,
    callback_data: ItLevelCallback,
    state: FSMContext,
) -> None:
    """Переключает уровень сложности IT-тренажёров из меню «💻 IT-игры».

    Новый уровень сохраняется в FSM и сразу виден на перерисованном меню:
    в тексте «🎯 Текущий уровень» и галочкой на выбранной кнопке.
    """
    await callback.answer()
    level = callback_data.level
    await set_it_level(state, level)
    text, markup = it_menu_screen(level)
    if not isinstance(callback.message, types.Message):
        return
    try:
        await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
    except TelegramBadRequest:
        # Сообщение устарело или не редактируется — отправляем новое.
        await callback.message.answer(text, reply_markup=markup, parse_mode="HTML")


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
