"""Общие хелперы тестов: моки Telegram, FSM, роутер и подмена запросов к ИИ.

Здесь живёт только инфраструктура, повторяющаяся в тестах игр: фейковое
сообщение и нажатие кнопки, прогон события через настоящий роутер игры,
``FSMContext`` поверх in-memory хранилища и перехват ``ask_ai_json``
с журналом вызовов.

Специфичные для конкретной игры проверки сюда не переносим — они остаются
в файлах ``test_*.py``.
"""

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, Protocol, cast
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

import services.ai_client

# Идентификаторы тестового чата: запись FSM одна на весь сценарий.
BOT_ID = 1
CHAT_ID = 100
USER_ID = 100

# ---------------------------------------------------------------------------
# Фейковое сообщение и нажатие кнопки
# ---------------------------------------------------------------------------


class FakeMessage:
    """Фейковый ``types.Message``: копит ответы и правки и возвращает себя.

    Хендлеры игр отправляют статусную плашку «⏳» через ``answer`` и удаляют её
    в ``run_with_status``, поэтому ``answer`` возвращает сам себя, а ``delete``
    просто считает удаления.
    """

    def __init__(self, text: str = "") -> None:
        self.text: str = text
        self.answers: list[str] = []
        self.edits: list[str] = []
        self.markups: list[types.InlineKeyboardMarkup | None] = []
        self.answer_markups: list[types.InlineKeyboardMarkup | None] = []
        self.deleted: int = 0
        # Telegram-поля: хендлеры читают ``from_user``, ошибки — ``chat``.
        self.from_user: types.User | None = None
        self.chat: types.Chat | None = None

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        """Запоминает текст ответа и клавиатуру, возвращает это же сообщение."""
        self.answers.append(text)
        self.answer_markups.append(reply_markup)
        return self

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        """Запоминает правку текста и клавиатуру, возвращает это же сообщение."""
        self.edits.append(text)
        self.markups.append(reply_markup)
        return self

    async def edit_reply_markup(
        self, reply_markup: types.InlineKeyboardMarkup | None = None, **kwargs: Any
    ) -> "FakeMessage":
        """Запоминает замену клавиатуры без правки текста."""
        self.markups.append(reply_markup)
        return self

    async def delete(self) -> None:
        """Сообщение можно удалить (это делает ``run_with_status``)."""
        self.deleted += 1


class FakeCallbackQuery:
    """Фейковое нажатие кнопки: ``data`` сигнала и фейковое сообщение.

    Роутерные тесты используют настоящий ``types.CallbackQuery`` (его требует
    фильтр ``CallbackData``), а этот класс остался для ``test_bot.py``: там
    ``from_user.id`` нужен обработчику ошибок.
    """

    def __init__(self, data: str = "", message: FakeMessage | None = None) -> None:
        self.data: str = data
        self.message: FakeMessage = message if message is not None else FakeMessage()
        self.answer: AsyncMock = AsyncMock()


def make_message(text: str = "") -> FakeMessage:
    """Фейковое входящее сообщение игрока (с текстом или без)."""
    return FakeMessage(text)


def make_callback(
    data: str = "",
    message: FakeMessage | None = None,
) -> FakeCallbackQuery:
    """Фейковое нажатие кнопки без сетевого ``answer`` (для ``test_bot.py``)."""
    return FakeCallbackQuery(data, message)


class BoostedMessage(FakeMessage):
    """Фейковое сообщение с заполненными Telegram-полями ``chat`` и ``from_user``.

    Обработчик ошибок ``bot.on_ai_overload`` читает ``message.chat.id``,
    ``/start`` — ``message.from_user.first_name``; остальным хендлерам эти
    поля не нужны, поэтому базовый :class:`FakeMessage` держит их пустыми.
    """

    def __init__(
        self,
        text: str = "",
        *,
        chat_id: int = CHAT_ID,
        user_id: int = USER_ID,
    ) -> None:
        super().__init__(text)
        self.chat = types.Chat.model_construct(id=chat_id, type="private")
        self.from_user = types.User.model_construct(
            id=user_id, is_bot=False, first_name="Аня"
        )


class BoostedCallbackQuery(FakeCallbackQuery):
    """Фейковое нажатие с ``from_user``: его ждёт обработчик ошибок."""

    def __init__(
        self,
        data: str = "",
        message: BoostedMessage | None = None,
        *,
        user_id: int = USER_ID,
    ) -> None:
        owner = message if message is not None else BoostedMessage(user_id=user_id)
        super().__init__(data, owner)
        self.from_user = types.User.model_construct(
            id=user_id, is_bot=False, first_name="Аня"
        )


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


@dataclass(frozen=True)
class Pressed:
    """Нажатие кнопки в прогоне по роутеру: сам ``query`` и его сообщение.

    ``message`` — уже ``FakeMessage``, поэтому тест без каст читает ``answers``
    и ``edits``, не спотыкаясь о широкий тип ``CallbackQuery.message``.
    """

    query: types.CallbackQuery
    message: FakeMessage


# Событие прогоняется через настоящий роутер: фильтры, FSM и хендлер игры.
class MessageRunner(Protocol):
    """Отправка текстового сообщения игрока через роутер игры."""

    async def __call__(
        self,
        router: Router,
        text: str,
        state: FSMContext,
        fake: FakeMessage | None = None,
    ) -> FakeMessage: ...


class CallbackRunner(Protocol):
    """Нажатие кнопки с ``data`` через роутер игры."""

    async def __call__(
        self,
        router: Router,
        data: str,
        state: FSMContext,
        message: FakeMessage | None = None,
    ) -> Pressed: ...


def make_callback_query(data: str, message: FakeMessage) -> types.CallbackQuery:
    """Настоящий ``types.CallbackQuery``: фильтр ``CallbackData`` требует его.

    Мок-объект из ``AsyncMock`` фильтр не принимает, поэтому собираем модель
    без валидации и кладём в неё фейковое сообщение. ``answer`` у модели
    нативный; его мокает ``event_router`` через ``patch.object``.
    """
    return types.CallbackQuery.model_construct(
        id="cb-1",
        chat_instance="1",
        data=data,
        message=message,
        from_user=types.User.model_construct(id=USER_ID, is_bot=False, first_name="A"),
    )


def message_of(query: types.CallbackQuery) -> FakeMessage:
    """Сообщение, на котором нажали кнопку, как :class:`FakeMessage`.

    aiogram типизирует ``CallbackQuery.message`` шире
    (``Message | InaccessibleMessage | None``), а тестам нужны ответы и правки
    фейкового сообщения. Заодно проверяется, что нажатие пришло с сообщением.
    """
    event = query.message
    assert isinstance(event, FakeMessage)
    return event


@pytest.fixture
def fake_callback(
    fake_message_type: type[FakeMessage],
) -> types.CallbackQuery:
    """Настоящее нажатие кнопки с фейковым сообщением (без корректного ``data``)."""
    return make_callback_query("", FakeMessage())


@dataclass(frozen=True)
class EventRouter:
    """Прогон события через настоящий роутер игры (фильтры, FSM, хендлер).

    ``callback(router, data, state)`` нажимает кнопку с ``data``;
    ``message(router, text, state)`` отправляет текст игрока. Возвращают событие,
    поэтому тест видит ответы бота и может проверить изменение FSM. Готовое
    ``fake`` можно передать, чтобы осмотреть событие даже после исключения.
    """

    callback: CallbackRunner
    message: MessageRunner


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

    async def callback(
        router: Router,
        data: str,
        state: FSMContext,
        message: FakeMessage | None = None,
    ) -> Pressed:
        """Нажимает кнопку с ``data`` и возвращает нажатие с его сообщением."""
        event = message if message is not None else FakeMessage()
        query = make_callback_query(data, event)
        with patch.object(types.CallbackQuery, "answer", new_callable=AsyncMock):
            await router.propagate_event(
                update_type="callback_query",
                event=query,
                state=state,
                raw_state=await state.get_state(),
            )
        return Pressed(query=query, message=event)

    async def message(
        router: Router,
        text: str,
        state: FSMContext,
        fake: FakeMessage | None = None,
    ) -> FakeMessage:
        """Отправляет текстовое сообщение и возвращает мок с ответами бота."""
        event = fake if fake is not None else make_message(text)
        await router.propagate_event(
            update_type="message",
            event=cast(types.TelegramObject, event),
            state=state,
            raw_state=await state.get_state(),
        )
        return event

    return EventRouter(callback=callback, message=message)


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
    return StorageKey(bot_id=BOT_ID, chat_id=CHAT_ID, user_id=USER_ID)


def make_fsm_context(
    storage_key: StorageKey,
    initial_data: dict[str, Any] | None = None,
    initial_state: State | str | None = None,
) -> FSMContext:
    """Настоящий ``FSMContext`` поверх ``MemoryStorage`` с готовыми данными.

    ``initial_state`` принимает и объект :class:`State`, и строку
    (``SomeStates.replying.state``): в хранилище ляжет строка — так же, как
    после настоящего ``set_state``.
    """
    storage = MemoryStorage()
    if isinstance(initial_state, State):
        state_value: str | None = initial_state.state
    else:
        state_value = initial_state
    record = storage.storage[storage_key]
    record.data = dict(initial_data or {})
    record.state = state_value
    return FSMContext(storage=storage, key=storage_key)


class FsmContextFactory(Protocol):
    """Фабрика ``FSMContext`` с рабочим in-memory хранилищем данных."""

    def __call__(
        self,
        initial_data: dict[str, Any] | None = None,
        initial_state: State | str | None = None,
    ) -> FSMContext: ...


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
        initial_state: State | str | None = None,
    ) -> FSMContext:
        """Создаёт контекст с начальными данными и состоянием."""
        return make_fsm_context(storage_key, initial_data, initial_state)

    return build


@pytest.fixture
def fsm_state(storage_key: StorageKey) -> FSMContext:
    """Один пустой ``FSMContext`` на тест: сценарий идёт шаг за шагом."""
    return make_fsm_context(storage_key)


# ---------------------------------------------------------------------------
# Подмена ИИ-клиента
# ---------------------------------------------------------------------------

# Пакеты игр, чьи ``ai.py`` вызывают ``ask_ai_json`` из ``services.ai_client``.
GAME_PACKAGES = (
    "courage",
    "devils_advocate",
    "echo",
    "fort",
    "manipulation",
    "mozgoboynya",
    "qa",
    "riddle",
    "sql",
    "truth",
)


@dataclass(frozen=True)
class AiCall:
    """Один перехваченный вызов ``ask_ai_json``."""

    system_prompt: str
    user_prompt: str
    temperature: float


@dataclass
class FakeAiClient:
    """Журнал запросов к ИИ и подменный ``ask_ai_json`` поверх него.

    ``responses`` — очередь ответов модели (словари с полями раунда); когда
    вызовов больше, чем пунктов очереди, повторяется последний ответ. Каждый
    запрос складывается в ``calls`` (:class:`AiCall`), поэтому тесты проверяют
    промпт и температуру без ``monkeypatch`` и ``AsyncMock`` в самих файлах.
    """

    responses: list[dict[str, Any]] = field(default_factory=list)
    model_name: str = "test/model"
    calls: list[AiCall] = field(default_factory=list)

    async def ask_ai_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, Any]:
        """Подмена ``ask_ai_json``: пишет вызов в журнал и отдаёт ответ."""
        self.calls.append(
            AiCall(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
            )
        )
        if not self.responses:
            return {"_model": self.model_name}
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        response = dict(self.responses[index])
        response.setdefault("_model", self.model_name)
        return response


def _ai_modules() -> list[ModuleType]:
    """Уже импортированные ``games/<game>/ai.py`` для подмены ``ask_ai_json``.

    Модули не импортируются здесь заново: файл теста импортирует нужную игру
    сам, поэтому достаточно подменить ссылку в загруженном модуле и не тянуть
    побочные эффекты импорта (например, чтение базы знаний QA) в другие тесты.
    """
    modules: list[ModuleType] = []
    for package in GAME_PACKAGES:
        module = sys.modules.get(f"games.{package}.ai")
        if module is not None:
            modules.append(module)
    return modules


class Stubber:
    """Замена ручных ``patch``-обёрток над функциями и константами модулей.

    ``async_function`` подменяет async-функцию моком (с ``result`` или
    ``error``), ``value`` — константу или синхронную функцию.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._monkeypatch = monkeypatch

    def async_function(
        self,
        target: str,
        *,
        result: Any = None,
        error: BaseException | None = None,
    ) -> AsyncMock:
        """Подменяет async-функцию моком с результатом или исключением."""
        mock = AsyncMock()
        if error is not None:
            mock.side_effect = error
        else:
            mock.return_value = result
        self._monkeypatch.setattr(target, mock)
        return mock

    def value(self, target: str, replacement: Any) -> None:
        """Подменяет значение модуля (константу или синхронную функцию)."""
        self._monkeypatch.setattr(target, replacement)


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Stubber:
    """Подменяет функции и константы модулей игры по полному пути.

    ``target`` — полный путь вида ``"games.echo.handler.generate_echo_round"``;
    ``monkeypatch`` сам импортирует модуль и откатит подмену после теста::

        stub.async_function("games.echo.handler.generate_echo_round", result=...)
        stub.value("games.manipulation.ai.pick_seed_word", lambda: "мост")
    """
    return Stubber(monkeypatch)


class FakeAiInstaller(Protocol):
    """Установщик подмены ``ask_ai_json`` с журналом вызовов."""

    def __call__(
        self,
        responses: list[dict[str, Any]] | None = None,
        model_name: str = "test/model",
    ) -> FakeAiClient: ...


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAiInstaller:
    """Подменяет ``ask_ai_json`` во всех играх и отдаёт журнал вызовов.

    Игры импортируют ``ask_ai_json`` по имени, поэтому подменяются и сам
    ИИ-клиент, и ссылки в каждом ``games/<game>/ai.py``::

        client = fake_ai([{"answer": "..."}])
        await generate_something()
        assert client.calls[0].temperature == 0.9
    """

    def install(
        responses: list[dict[str, Any]] | None = None,
        model_name: str = "test/model",
    ) -> FakeAiClient:
        """Устанавливает подмену с очередью ответов и именем модели."""
        client = FakeAiClient(list(responses or []), model_name)
        monkeypatch.setattr(services.ai_client, "ask_ai_json", client.ask_ai_json)
        for module in _ai_modules():
            monkeypatch.setattr(module, "ask_ai_json", client.ask_ai_json)
        return client

    return install


# ---------------------------------------------------------------------------
# Плоские наборы кнопок
# ---------------------------------------------------------------------------


def callbacks_of(markup: types.InlineKeyboardMarkup | None) -> set[str]:
    """Плоский набор ``callback_data`` клавиатуры — без привязки к рядам."""
    if markup is None:
        return set()
    return {
        str(button.callback_data)
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data is not None
    }


def texts_of(markup: types.InlineKeyboardMarkup | None) -> set[str]:
    """Плоский набор текстов кнопок клавиатуры."""
    if markup is None:
        return set()
    return {button.text for row in markup.inline_keyboard for button in row}
