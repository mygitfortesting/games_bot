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
- клики владельца бота (``ADMIN_ID``) можно не логировать, если ``ADMIN_ID`` задан.

Переменные окружения:
- ``LOG_CHAT_ID`` — ID приватного канала/чата для логов (например ``-1001234567890``).
- ``ADMIN_ID`` — ID владельца бота, чьи действия не логируются (необязательно).
"""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from common_keyboards import MainButton

logger = logging.getLogger(__name__)

# Расшифровка callback_data кнопок в человекочитаемые названия.
# Внутренние шаги игр (номера вариантов, переходы по раундам) сюда не входят —
# для них в лог уходит само значение callback_data.


# Автоматически берём пары (callback_data: текст кнопки) из единого Enum кнопок
CALLBACK_TITLES: dict[str, str] = {btn.cb: btn.text for btn in MainButton}


# Расшифровка команд бота.
COMMAND_TITLES: dict[str, str] = {
    "/start": "🏠 команда /start",
    "/prov": "🧠 команда /prov",
    "/logic": "🧩 команда /logic",
    "/help": "ℹ️ команда /help",
}

# Подпись для текстового ответа игрока в игре.
TEXT_REPLY_LABEL = "✍️ Отправил текстовый ответ"


def _describe_action(event: Update) -> str | None:
    """Превращает ``Update`` в понятное описание действия пользователя.

    Возвращает ``None``, если апдейт не содержит действий, которые мы логируем
    (например служебные обновления без пользователя).
    """
    if event.callback_query is not None:
        data = event.callback_query.data or ""
        return CALLBACK_TITLES.get(data, f"🔘 Кнопка: {data}" if data else "🔘 Кнопка")
    message = event.message
    if message is not None:
        if message.text and message.text.startswith("/"):
            # Отбрасываем аргументы команды: "/start@bot args" → "/start".
            command = message.text.split()[0].split("@")[0].lower()
            return COMMAND_TITLES.get(command, f"⌨️ Команда {command}")
        if message.text:
            return TEXT_REPLY_LABEL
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
        self, log_chat_id: str | int | None = None, admin_id: str | int | None = None
    ) -> None:
        """Читает настройки ленты событий из окружения.

        - ``LOG_CHAT_ID`` — ID приватного канала/чата для логов. Пустое значение —
          тихий режим (ничего не отправляем).
        - ``ADMIN_ID`` — ID владельца бота: его клики не логируются. Необязателен.

        Аргументы ``log_chat_id`` / ``admin_id`` нужны только для тестов: если они
        не переданы, значения берутся из ``os.getenv``.
        """
        super().__init__()
        chat = log_chat_id if log_chat_id is not None else os.getenv("LOG_CHAT_ID", "")
        self.log_chat_id: str = str(chat or "").strip()
        admin = admin_id if admin_id is not None else os.getenv("ADMIN_ID", "")
        self.admin_id: str = str(admin or "").strip()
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
        2. Собирает текст лога; клики владельца (``ADMIN_ID``) пропускает.
        3. Запускает отправку через ``asyncio.create_task`` и **не ждёт** её.
        4. Возвращает результат хендлера — обновление обрабатывается как обычно.
        """
        # Тихий режим: канала нет — не тратим время на сборку сообщения.
        if not self.log_chat_id or not isinstance(event, Update):
            return await handler(event, data)

        try:
            text = self._build_log_text(event)
            bot = data.get("bot")
            # Без бота (например в тестах) или без полезного действия — молчим.
            if text is not None and bot is not None:
                # create_task запускает корутину отдельно: бот не ждёт Telegram.
                task = asyncio.create_task(self._send_log(bot, text))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        except Exception as exc:  # noqa: BLE001 — лента не должна ломать бота
            logger.warning("Не удалось подготовить событие лога: %s", exc)

        # Обязательно передаём управление дальше — иначе хендлеры не сработают.
        return await handler(event, data)

    def _build_log_text(self, event: Update) -> str | None:
        """Собирает текст события или ``None``, если логировать нечего."""
        action = _describe_action(event)
        if action is None:
            return None
        user = event.message.from_user if event.message else None
        if user is None and event.callback_query is not None:
            user = event.callback_query.from_user
        if user is None:
            return None
        # Клики владельца бота можно не логировать, чтобы лента не шумела.
        if self.admin_id and str(user.id) == self.admin_id:
            return None
        name = " ".join(part for part in (user.first_name, user.last_name) if part)
        username = f" (@{user.username})" if user.username else ""
        who = f"{name or 'без имени'}{username}, id {user.id}"
        return f"{action}\n👤 {who}"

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
