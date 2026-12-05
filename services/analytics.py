"""Тихая лента событий: фоновая отправка действий пользователей в лог-канал.

Модуль содержит **асинхронный middleware** (``BaseMiddleware`` из aiogram 3), который
перехватывает все входящие обновления Telegram и отправляет короткое человекочитаемое
сообщение в приватный Telegram-канал (``LOG_CHAT_ID``). Никаких внешних сервисов
аналитики не используется — только сам Telegram, поэтому лента бесплатна.

Middleware подключён на уровень ``Dispatcher.update``, то есть видит **каждое**
обновление до того, как оно попадёт в хендлеры игр.

Ключевые принципы:
- отправка идёт **в фоне** через ``asyncio.create_task(...)``, поэтому бот не ждёт
  отправки лога и хендлеры выполняются с обычной скоростью;
- любые ошибки отправки глушатся в ``try ... except Exception``: лента событий
  никогда не должна ронять и не должна замедлять работу бота;
- если переменная окружения ``LOG_CHAT_ID`` не задана, middleware работает в
  «тихом режиме» — просто передаёт управление дальше без отправки;
- клики владельца бота (``ADMIN_ID``) можно не логировать, если ``ADMIN_ID`` задан;
- промежуточные переходы по меню (``menu:main``, ``menu:lab``, ``menu:logic``)
  в ленту не попадают, чтобы не спамить канал.

Закреплённый живой дашборд:
- при запуске бота ``init_dashboard(bot)`` сам отправляет в ``LOG_CHAT_ID`` стартовое
  сообщение со счётчиками, запоминает его ID и закрепляет вверху канала;
- если переменная ``STATS_MSG_ID`` задана заранее (дашборд отправлен вручную), новое
  сообщение не создаётся — правится уже существующее;
- при значимых событиях (/start и запуск игры) middleware обновляет счётчики в
  памяти и **редактирует** сообщение методом ``bot.edit_message_text``: там видно
  число уникальных пользователей за сессию и число запусков по каждой игре.

Переменные окружения:
- ``LOG_CHAT_ID`` — ID приватного канала/чата для логов (например ``-1001234567890``).
- ``ADMIN_ID`` — ID владельца бота, чьи действия не логируются (необязательно).
- ``STATS_MSG_ID`` — ID закреплённого сообщения-дашборда (необязательно: без неё
  дашборд создаётся и закрепляется автоматически при запуске).
"""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from aiogram import BaseMiddleware
from aiogram.filters.callback_data import CallbackData
from aiogram.types import TelegramObject, Update

from common_keyboards import BOT_COMMANDS, ButtonSpec, MainButton, MainCb
from games.ai_llm.keyboards import AiLlmButton
from games.courage.keyboards import CourageButton
from games.devils_advocate.keyboards import DevilButton
from games.echo.keyboards import EchoButton, EchoCallback
from games.fort.keyboards import FortButton
from games.git.keyboards import GitButton
from games.linux.keyboards import LinuxButton
from games.manipulation.keyboards import ManipulationButton
from games.mozgoboynya.keyboards import MozgButton
from games.playwright.keyboards import PlaywrightButton, PlaywrightTopicCallback
from games.python.keyboards import PythonButton, PythonTopicCallback
from games.qa.keyboards import QaButton
from games.riddle.keyboards import RiddleButton
from games.sql.keyboards import SqlButton, SqlTopicCallback
from games.truth.keyboards import TruthAnswerCallback, TruthButton, TruthTopicCallback

logger = logging.getLogger(__name__)


# Расшифровка callback_data кнопок в человекочитаемые названия.
# Автоматически берём пары (callback_data: текст кнопки) из Enum кнопок всех игр и
# главного меню: руками строки не пишем, названия меняются вместе с кнопками.
BUTTON_ENUMS: tuple[Iterable[ButtonSpec], ...] = (
    MainButton,
    EchoButton,
    CourageButton,
    ManipulationButton,
    DevilButton,
    TruthButton,
    RiddleButton,
    FortButton,
    MozgButton,
    QaButton,
    SqlButton,
    PythonButton,
    PlaywrightButton,
    LinuxButton,
    GitButton,
    AiLlmButton,
)

CALLBACK_TITLES: dict[str, str] = {}
for _buttons in BUTTON_ENUMS:
    for _btn in _buttons:
        # Одно callback_data могут делить две кнопки («Начать» и «Следующая»),
        # поэтому первое название оставляем, а дубли не перезаписывают его.
        CALLBACK_TITLES.setdefault(str(_btn.cb), _btn.text)

# Параметризованные CallbackData: фабрика → шаблон подписи. Фабрики распаковывают
# callback_data сами (``.unpack``), а поля подставляются в шаблон через ``format``.
PARAM_TITLES: dict[type[CallbackData], str] = {
    TruthTopicCallback: "🎯 Выбор темы в Правде или лжи",
    TruthAnswerCallback: "✅❌ Ответ в Правде или лжи: {choice_text}",
    EchoCallback: "🪞 Выбор паттерна в Эхо: вариант {choice_text}",
    SqlTopicCallback: "📚 Выбор темы в SQL-тренажёре",
    PythonTopicCallback: "📚 Выбор темы в Python-тренажёре",
    PlaywrightTopicCallback: "📚 Выбор темы в Playwright-тренажёре",
}

# Ответ «Правда или ложь» словами: названия берём из кнопок TruthButton.
TRUTH_CHOICE_TITLES: dict[bool, str] = {
    True: TruthButton.TRUE.text,
    False: TruthButton.FALSE.text,
}

# Расшифровка команд бота — подписи из общих BOT_COMMANDS (common_keyboards).
COMMAND_TITLES: dict[str, str] = {cmd.slash: cmd.log_text for cmd in BOT_COMMANDS}

# Переходы по меню, которые в ленту не пишем — это шум, а не действие.
# Открытие игры (``MainCb.LAB_*`` / ``MainCb.IT_*``) остаётся в ленте и в
# статистике: это запуск игры, а не навигация.
NOISE_CALLBACKS: frozenset[str] = frozenset(
    {
        MainCb.MENU_MAIN,
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    }
)

# Callback_data запуска игры → название игры из текста кнопки MainButton.
GAME_LAUNCHES: dict[str, str] = {
    btn.cb: btn.text
    for btn in (
        MainButton.LAB_DEVIL,
        MainButton.LAB_ECHO,
        MainButton.LAB_COURAGE,
        MainButton.LAB_MANIPULATION,
        MainButton.TRUTH_OR_FALSE,
        MainButton.RIDDLE,
        MainButton.LAB_FORT,
        MainButton.LAB_MOZG,
        MainButton.IT_QA,
        MainButton.IT_SQL,
        MainButton.IT_PYTHON,
        MainButton.IT_PLAYWRIGHT,
        MainButton.IT_LINUX,
        MainButton.IT_GIT,
        MainButton.IT_AI_LLM,
    )
}

# Подпись для текстового ответа игрока в игре.
TEXT_REPLY_LABEL = "✍️ Отправил текстовый ответ"


@dataclass(frozen=True)
class _Event:
    """Разобранное действие пользователя: текст события и служебные данные."""

    text: str
    user_id: int
    user_name: str
    callback_data: str | None
    command: str | None


def _user_name(user: Any) -> str:
    """Человекочитаемое имя игрока для ленты: полное имя и @username, если есть."""
    name = user.full_name or user.first_name or "без имени"
    return f"{name} (@{user.username})" if user.username else name


def _parse_callback(data: str) -> str:
    """Превращает ``callback_data`` в понятную подпись.

    1. Простые сигналы берутся из ``CALLBACK_TITLES`` (текст кнопки).
    2. Параметризованные — из ``PARAM_TITLES`` с распаковкой полей.
    3. Всё остальное логируется исходным значением.
    """
    title = CALLBACK_TITLES.get(data)
    if title is not None:
        return title
    for callback_type, template in PARAM_TITLES.items():
        try:
            unpacked: CallbackData = callback_type.unpack(data)
        except (TypeError, ValueError):
            continue
        values: dict[str, Any] = unpacked.model_dump()
        choice = values.get("choice")
        if isinstance(choice, bool):
            # Ответ викторины: True → «✅ Правда», False → «❌ Ложь».
            values["choice_text"] = TRUTH_CHOICE_TITLES[choice]
        elif isinstance(choice, int):
            # Кнопки-цифры в «Эхо» нумеруются с единицы для игрока.
            values["choice_text"] = str(choice + 1)
        return template.format(**values)
    return f"🔘 Кнопка: {data}" if data else "🔘 Кнопка"


def _describe_event(event: Update) -> _Event | None:
    """Превращает ``Update`` в описание действия или ``None`` (логировать нечего)."""
    if event.callback_query is not None:
        user = event.callback_query.from_user
        data = event.callback_query.data or ""
        return _Event(
            text=_parse_callback(data),
            user_id=user.id,
            user_name=_user_name(user),
            callback_data=data or None,
            command=None,
        )
    message = event.message
    if message is None or message.from_user is None:
        return None
    user = message.from_user
    user_name = _user_name(user)
    if message.text and message.text.startswith("/"):
        # Отбрасываем аргументы команды: "/start@bot args" → "/start".
        command = message.text.split()[0].split("@")[0].lower()
        text = COMMAND_TITLES.get(command, f"⌨️ Команда {command}")
        return _Event(
            text=text,
            user_id=user.id,
            user_name=user_name,
            callback_data=None,
            command=command,
        )
    if message.text:
        return _Event(
            text=TEXT_REPLY_LABEL,
            user_id=user.id,
            user_name=user_name,
            callback_data=None,
            command=None,
        )
    return None


class TelegramLogMiddleware(BaseMiddleware):
    """Middleware, который фоново пишет действия пользователей в лог-канал.

    ``BaseMiddleware`` — базовый класс aiogram 3 для middleware. Его метод
    ``__call__`` получает ``event`` (здесь — ``Update``), ``data`` (данные
    контекста вызова, в том числе ``bot``) и ``handler`` (следующий шаг обработки).
    Middleware **обязан** вернуть результат ``await handler(...)``, иначе обновление
    не будет обработано хендлерами.

    Подключение в ``bot.py``::

        dp.update.outer_middleware(TelegramLogMiddleware())

    ``outer_middleware`` срабатывает на входе в апдейт — до фильтров и хендлеров.
    """

    def __init__(
        self,
        log_chat_id: str | int | None = None,
        admin_id: str | int | None = None,
        stats_msg_id: str | int | None = None,
    ) -> None:
        """Читает настройки ленты событий из окружения.

        - ``LOG_CHAT_ID`` — ID приватного канала/чата для логов. Пустое значение —
          тихий режим (ничего не отправляем).
        - ``ADMIN_ID`` — ID владельца бота: его клики не логируются. Необязателен.
        - ``STATS_MSG_ID`` — ID закреплённого сообщения-дашборда. Необязателен.

        Аргументы нужны только для тестов: если они не переданы, значения берутся
        из ``os.getenv``.
        """
        super().__init__()
        chat = log_chat_id if log_chat_id is not None else os.getenv("LOG_CHAT_ID", "")
        self.log_chat_id: str = str(chat or "").strip()
        admin = admin_id if admin_id is not None else os.getenv("ADMIN_ID", "")
        self.admin_id: str = str(admin or "").strip()
        stats = (
            stats_msg_id if stats_msg_id is not None else os.getenv("STATS_MSG_ID", "")
        )
        self.stats_msg_id: str = str(stats or "").strip()
        # Счётчики живого дашборда: уникальные пользователи и запуски по играм.
        self._users: set[int] = set()
        self._launches: dict[str, int] = {}
        self._stats_lock = asyncio.Lock()
        # Ссылки на фоновые задачи держим здесь, чтобы сборщик мусора их не убил.
        self._tasks: set[asyncio.Task[None]] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        """Пишет действие в лог-канал в фоне и передаёт управление дальше.

        1. Если ``LOG_CHAT_ID`` нет — сразу ``return await handler(event, data)``
           (тихий режим).
        2. Собирает текст лога; клики владельца (``ADMIN_ID``) и шум меню пропускает.
        3. Запускает отправку через ``asyncio.create_task`` (и обновление дашборда)
           и **не ждёт** её.
        4. Возвращает результат хендлера — обновление обрабатывается как обычно.
        """
        # Тихий режим: канала нет — не тратим время на сборку сообщения.
        if not self.log_chat_id or not isinstance(event, Update):
            return await handler(event, data)

        try:
            parsed = _describe_event(event)
            bot = data.get("bot")
            if parsed is not None and bot is not None:
                # Клики владельца бота не логируются, но в статистике учитываются:
                # иначе тестовые прогоны владельца не было бы видно на дашборде.
                is_admin = bool(self.admin_id and str(parsed.user_id) == self.admin_id)
                is_noise = parsed.callback_data in NOISE_CALLBACKS
                if not is_noise and not is_admin:
                    # create_task запускает корутину отдельно: бот не ждёт Telegram.
                    self._spawn(self._send_log(bot, self._build_log_text(parsed)))
                if parsed.command == "/start" or parsed.callback_data is not None:
                    self._spawn(self._update_stats(bot, parsed))
        except Exception as exc:  # noqa: BLE001 — лента не должна ломать бота
            logger.warning("Не удалось подготовить событие лога: %s", exc)

        # Обязательно передаём управление дальше — иначе хендлеры не сработают.
        return await handler(event, data)

    def _spawn(self, coro: Awaitable[None]) -> None:
        """Запускает корутину в фоне, не дожидаясь её завершения."""
        task: asyncio.Task[None] = asyncio.create_task(coro)  # type: ignore[arg-type]
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    def _build_log_text(parsed: _Event) -> str:
        """Добавляет к действию подпись автора события."""
        return f"{parsed.text}\n👤 {parsed.user_name}, id {parsed.user_id}"

    async def init_dashboard(self, bot: Any) -> None:
        """Создаёт и закрепляет живой дашборд при запуске бота.

        - Без ``LOG_CHAT_ID`` дашборда нет — метод ничего не делает.
        - Если ``STATS_MSG_ID`` уже задан в окружении (дашборд закреплён вручную),
          новое сообщение не создаётся — будем править существующее.
        - Иначе отправляет в лог-канал стартовое ``render_stats()``, запоминает
          ID сообщения в ``self.stats_msg_id`` и закрепляет его вверху канала.

        Ошибки Telegram (нет прав на закрепление, канал недоступен) глотаются:
        запуск бота из-за статистики падать не должен.
        """
        if not self.log_chat_id or self.stats_msg_id:
            return
        try:
            message: Any = await bot.send_message(
                chat_id=self.log_chat_id,
                text=self.render_stats(),
                disable_notification=True,
            )
            self.stats_msg_id = str(message.message_id)
        except Exception as exc:  # noqa: BLE001 — дашборд не должен ломать запуск
            logger.warning("Не удалось отправить дашборд статистики: %s", exc)
            return
        try:
            await bot.pin_chat_message(
                chat_id=self.log_chat_id,
                message_id=int(self.stats_msg_id),
                disable_notification=True,
            )
        except Exception as exc:  # noqa: BLE001 — нет прав на закрепление — не беда
            logger.warning("Не удалось закрепить дашборд статистики: %s", exc)

    async def _update_stats(self, bot: Any, parsed: _Event) -> None:
        """Обновляет счётчики и, если задан ``STATS_MSG_ID``, правит дашборд."""
        # /start считается за начало сессии пользователя; запуск игры — за игру.
        game = GAME_LAUNCHES.get(parsed.callback_data or "")
        if parsed.command != "/start" and game is None:
            return
        async with self._stats_lock:
            self._users.add(parsed.user_id)
            if game is not None:
                self._launches[game] = self._launches.get(game, 0) + 1
            if not self.stats_msg_id:
                return
            try:
                await bot.edit_message_text(
                    chat_id=self.log_chat_id,
                    message_id=int(self.stats_msg_id),
                    text=self.render_stats(),
                )
            except Exception as exc:  # noqa: BLE001 — дашборд не должен ломать бота
                logger.warning("Не удалось обновить дашборд статистики: %s", exc)

    def render_stats(self) -> str:
        """Собирает текст закреплённого сообщения-дашборда."""
        if self._launches:
            games = "\n".join(
                f"{name}: {count}" for name, count in sorted(self._launches.items())
            )
        else:
            games = "пока никто не играл"
        return (
            "📊 Живая статистика сессии\n"
            f"👥 Уникальных пользователей: {len(self._users)}\n"
            f"🎮 Запуски игр:\n{games}"
        )

    async def _send_log(self, bot: Any, text: str) -> None:
        """Фоновая отправка события в лог-канал; ошибки только логируются."""
        try:
            await bot.send_message(
                chat_id=self.log_chat_id,
                text=text,
                disable_notification=True,
            )
        except Exception as exc:  # noqa: BLE001 — лента не должна ломать бота
            logger.warning("Не удалось отправить событие в лог-канал: %s", exc)
