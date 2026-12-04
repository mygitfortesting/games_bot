"""Фикстуры pytest для тестов бота.

Классы, протоколы и фабрики моков живут в ``tests/helpers.py``; здесь только
``@pytest.fixture`` и константы конфигурации. Тесты импортируют хелперы
напрямую из ``helpers``, а фикстуры получают через параметры функции.
"""

from collections.abc import Callable
from typing import Any

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from helpers import (
    BOT_ID,
    CHAT_ID,
    GAME_PACKAGES,
    USER_ID,
    EventRouter,
    FakeAiClient,
    FakeAiInstaller,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    install_fake_ai,
    make_callback_query,
    make_fsm_context,
    make_storage_key,
)

__all__ = ["BOT_ID", "CHAT_ID", "GAME_PACKAGES", "USER_ID"]


# ---------------------------------------------------------------------------
# Фикстуры Telegram-моков
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> type[FakeMessage]:
    """Подменяет ``types.Message`` на :class:`FakeMessage` на время теста.

    Хендлеры проверяют ``isinstance(callback.message, types.Message)`` и иначе
    молча выходят, поэтому подмена нужна всем сценариям с нажатиями кнопок.
    Её запрашивает ``event_router``, а тесты напрямую — через ``fake_message``.

    Фикстура не ``autouse``: она подменяет класс в общем модуле aiogram, поэтому
    тесты, которым нужен настоящий ``types.Message`` (``MagicMock(spec=...)``),
    сами запрашивают её и не зависят от порядка запуска.
    """
    monkeypatch.setattr(types, "Message", FakeMessage)
    return FakeMessage


@pytest.fixture
def fake_message(fake_message_type: type[FakeMessage]) -> FakeMessage:
    """Новое фейковое сообщение; ``types.Message`` уже подменён на этот класс."""
    return FakeMessage()


@pytest.fixture
def fake_callback(
    fake_message_type: type[FakeMessage],
) -> types.CallbackQuery:
    """Настоящее нажатие кнопки с фейковым сообщением (без корректного ``data``)."""
    return make_callback_query("", FakeMessage())


# ---------------------------------------------------------------------------
# Прогон события через роутер
# ---------------------------------------------------------------------------


@pytest.fixture
def event_router(fake_message_type: type[FakeMessage]) -> EventRouter:
    """Прогоняет события через настоящий роутер игры, а не вызывает хендлер вручную.

    Так проверяются и фильтры (``F.data``, ``CallbackData``, состояние FSM), и
    поведение хендлера: тест видит, сработал ли нужный обработчик, что ушло
    игроку и как изменился FSM. ``raw_state`` передаётся так же, как его
    подставляет ``Dispatcher``, иначе ``StateFilter`` не пропустит событие.

    Ответ бота на нажатие происходит через ``types.CallbackQuery.answer``,
    которое в модели делает сетевой запрос: на время теста оно подменяется
    ``AsyncMock``.
    """
    return EventRouter.build()


@pytest.fixture
def game_router() -> Callable[[Router], Router]:
    """Возвращает роутер игры как есть: у него есть ``propagate_event``.

    Хелпер нужен, чтобы в тестах не было своей обёртки над конкретной игрой::

        router = game_router(courage_router)
        pressed = await event_router.callback(router, CourageCb.START, fsm_state)

    Пересобирать дерево роутеров нельзя: дочерний роутер уже привязан к
    прежнему родителю, и ``include_router`` на новом корне молча не работает.
    """

    def select(router: Router) -> Router:
        """Возвращает переданный роутер."""
        return router

    return select


# ---------------------------------------------------------------------------
# FSMContext поверх in-memory хранилища
# ---------------------------------------------------------------------------


@pytest.fixture
def storage_key() -> StorageKey:
    """Ключ записи FSM для тестового пользователя в тестовом чате."""
    return make_storage_key()


@pytest.fixture
def fsm_context(storage_key: StorageKey) -> FsmContextFactory:
    """Фабрика изолированных ``FSMContext`` с рабочим хранилищем данных.

    Каждый вызов создаёт собственное хранилище, поэтому сценарии тестов не
    делят общие данные::

        state = fsm_context({"manipulation_round": ROUND}, States.replying)
        await handler(message, state)
        assert await state.get_state() is None
    """

    def build(
        initial_data: dict[str, Any] | None = None,
        initial_state: Any = None,
    ) -> FSMContext:
        """Создаёт контекст с начальными данными и состоянием."""
        return make_fsm_context(storage_key, initial_data, initial_state)

    return build


@pytest.fixture
def fsm_state(storage_key: StorageKey) -> FSMContext:
    """Один пустой ``FSMContext`` на тест: сценарий идёт шаг за шагом."""
    return make_fsm_context(storage_key)


# ---------------------------------------------------------------------------
# Подмена ИИ-клиента и функций модулей
# ---------------------------------------------------------------------------


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Stubber:
    """Подменяет функции и константы модулей игры по полному пути.

    ``target`` — полный путь вида ``"games.echo.handler.generate_echo_round"``;
    ``monkeypatch`` сам импортирует модуль и откатит подмену после теста::

        stub.async_function("games.echo.handler.generate_echo_round", result=...)
        stub.value("games.manipulation.ai.pick_seed_word", lambda: "мост")
    """
    return Stubber(monkeypatch)


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAiInstaller:
    """Подменяет ``ask_ai_json`` во всех играх и отдаёт журнал вызовов.

    Игры импортируют ``ask_ai_json`` по имени, поэтому подменяются и сам
    ИИ-клиент, и ссылки в каждом ``games/<game>/ai.py``::

        client = fake_ai([{"answer": "..."}])
        await generate_something()
        assert client.calls[0].temperature == DEFAULT_TEMPERATURE_GENERATE
    """

    def install(
        responses: list[dict[str, Any]] | None = None,
        model_name: str = "test/model",
    ) -> FakeAiClient:
        """Устанавливает подмену с очередью ответов и именем модели."""
        return install_fake_ai(monkeypatch, responses, model_name)

    return install
