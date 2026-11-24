"""Аналитика Graspil: фоновая отправка каждого Update из aiogram в Graspil.

Модуль содержит **асинхронный middleware** (``BaseMiddleware`` из aiogram 3), который
перехватывает все входящие обновления Telegram и отправляет их копию в сервис
аналитики Graspil. Middleware подключён на уровень ``Dispatcher.update``, то есть
видит **каждое** обновление (сообщения, callback-запросы, инлайн-запросы и т.д.)
до того, как оно попадёт в хендлеры игр.

Ключевые принципы:
- отправка идёт **в фоне** через ``asyncio.create_task(...)``, поэтому бот не ждёт
  ответа Graspil и хендлеры выполняются с обычной скоростью;
- любые ошибки сети/аналитики глушатся в ``try ... except Exception``: аналитика
  никогда не должна ронять и не должна замедлять работу бота;
- если переменная окружения ``GRASPIL_API_KEY`` не задана, middleware работает в
  «тихом режиме» — просто передаёт управление дальше без сетевых запросов.
"""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update
from aiohttp import ClientSession, ClientTimeout

logger = logging.getLogger(__name__)

# Официальный эндпоинт Graspil для пакетной отправки обновлений Telegram.
GRASPIL_BATCH_URL = "https://api.graspil.com/v1/send-batch-update"
# Таймаут сетевого запроса: аналитика не важнее работы бота, 3 секунд достаточно.
GRASPIL_TIMEOUT_SECONDS = 3.0


class GraspilMiddleware(BaseMiddleware):
    """Middleware, который фоново отправляет каждый ``Update`` в Graspil.

    ``BaseMiddleware`` — базовый класс aiogram 3 для middleware. Его метод
    ``__call__`` получает ``event`` (тип зависит от уровня подключения: здесь —
    ``Update``), ``data`` (данные контекста вызова) и ``handler`` (следующий шаг
    цепочки обработки). Middleware **обязан** вернуть результат ``await handler(...)``,
    иначе обновление не будет обработано хендлерами.

    Подключение в ``bot.py``::

        dp.update.outer_middleware(GraspilMiddleware())

    ``outer_middleware`` срабатывает на входе в апдейт — до фильтров и хендлеров.
    """

    def __init__(self, api_key: str | None = None) -> None:
        """Читает ключ Graspil из окружения (``GRASPIL_API_KEY``).

        Аргумент ``api_key`` нужен только для тестов: если он не передан, ключ
        берётся из ``os.getenv``. Пустой ключ — тихий режим.
        """
        super().__init__()
        key = api_key if api_key is not None else os.getenv("GRASPIL_API_KEY", "")
        self.api_key: str = key.strip()
        # Ссылки на фоновые задачи держим здесь, чтобы сборщик мусора их не убил.
        self._tasks: set[asyncio.Task[None]] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        """Отправляет апдейт в Graspil в фоне и передаёт управление дальше.

        1. Если ключа нет — сразу ``return await handler(event, data)`` (тихий режим).
        2. Сериализует ``Update`` в JSON-словарь (``model_dump`` с ``mode="json"``,
           чтобы дата превратилась в строку, а не в ``datetime``).
        3. Запускает отправку через ``asyncio.create_task`` и **не ждёт** её.
        4. Возвращает результат хендлера — так обновление обрабатывается как обычно.
        """
        # Тихий режим: ключа нет — не тратим время и не шлём сетевые запросы.
        if not self.api_key:
            return await handler(event, data)

        if isinstance(event, Update):
            # mode="json" — сериализуемый вид (datetime → ISO-строка и т.п.),
            # exclude_none — не тащим в аналитику десятки пустых полей.
            update_dict = event.model_dump(mode="json", exclude_none=True)
            # create_task запускает корутину отдельно: бот не ждёт Graspil.
            task = asyncio.create_task(self._send_update(update_dict))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        # Обязательно передаём управление дальше — иначе хендлеры не сработают.
        return await handler(event, data)

    async def _send_update(self, update_dict: dict[str, Any]) -> None:
        """Фоновая отправка одного ``Update`` в ``send-batch-update`` Graspil.

        Тело запроса — массив из одного элемента:
        ``[{"date": <ISO-время UTC>, "update": <сериализованный Update>}]``.
        Любая ошибка (сеть, таймаут, неожиданный формат) только логируется.
        """
        payload = [
            {
                # Время отправки в UTC с миллисекундной точностью.
                "date": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "update": update_dict,
            }
        ]
        headers = {
            "Content-Type": "application/json",
            "Api-Key": self.api_key,
        }
        try:
            timeout = ClientTimeout(total=GRASPIL_TIMEOUT_SECONDS)
            async with (
                ClientSession(timeout=timeout) as session,
                session.post(
                    GRASPIL_BATCH_URL, json=payload, headers=headers
                ) as response,
            ):
                # Тело читаем, чтобы соединение закрылось корректно.
                await response.text()
        except Exception:  # noqa: BLE001 — аналитика не должна ломать бота
            logger.debug("Не удалось отправить апдейт в Graspil", exc_info=True)
