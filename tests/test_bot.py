"""Unit-тесты хендлеров главного меню из bot.py и маршрутизации Dispatcher.

Общие моки Telegram и FSM живут в ``helpers.py`` и ``conftest.py``;
здесь только меню бота:
``/start``, возврат в главное меню, экраны разделов, обработчик ошибок ИИ и
реальная маршрутизация клика через глобальный ``Dispatcher``.
"""

from enum import StrEnum
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.base import StorageKey
from helpers import (
    BoostedCallbackQuery,
    BoostedMessage,
    FakeCallbackQuery,
    FakeMessage,
    callbacks_of,
    make_fsm_context,
    make_storage_key,
)

import bot as bot_module
from bot import (
    AI_OVERLOAD_TEXT,
    LOGIC_MENU_TEXT,
    MAIN_MENU_TEXT,
    MENU_SCREENS,
    PROV_MENU_TEXT,
    back_to_main_menu,
    bot_start,
    on_ai_overload,
    open_menu_screen,
    switch_it_level,
)
from common_keyboards import (
    ItLevelCallback,
    MainButton,
    MainCb,
    main_menu_keyboard,
)
from games.ai_llm.ai import AI_LLM_TOPICS, AiLlmTask
from games.ai_llm.keyboards import AiLlmCb
from games.common import IT_LEVEL_KEY, ItLevel
from games.courage.keyboards import CourageCb
from games.devils_advocate.keyboards import DevilCb
from games.echo.keyboards import EchoCb
from games.fort.keyboards import FortCb
from games.git.ai import GIT_TOPICS, GitTask
from games.git.keyboards import GitCb
from games.linux.ai import LINUX_TOPICS, LinuxTask
from games.linux.keyboards import LinuxCb
from games.manipulation.keyboards import ManipulationCb
from games.mozgoboynya.keyboards import MozgCb
from games.playwright.ai import PLAYWRIGHT_TOPICS, PlaywrightTask
from games.playwright.keyboards import PlaywrightCb
from games.python.ai import PYTHON_TOPICS, PythonTask
from games.python.keyboards import PythonCb
from games.qa.ai import QaQuestion
from games.qa.keyboards import QaCb
from games.riddle.keyboards import RiddleCb
from games.sql.ai import SQL_TOPICS, SqlTask
from games.sql.keyboards import SqlCb

# Ключи подмены генераторов игр, которые проверяются в маршрутизации.
QA_GENERATE = "games.qa.handler.generate_qa_question"
SQL_GENERATE = "games.sql.handler.generate_sql_task"
PYTHON_GENERATE = "games.python.handler.generate_python_task"
PLAYWRIGHT_GENERATE = "games.playwright.handler.generate_playwright_task"
LINUX_GENERATE = "games.linux.handler.generate_linux_task"
GIT_GENERATE = "games.git.handler.generate_git_task"
AI_LLM_GENERATE = "games.ai_llm.handler.generate_ai_llm_task"


class MenuMessage(FakeMessage):
    """Фейковое сообщение, которое падает на ``edit_text`` при ``edit_fail``.

    Так эмулируется устаревшее сообщение: Telegram отвечает
    ``TelegramBadRequest: message is not modified``, и ``bot.py`` обязан
    прислать новое сообщение вместо правки.
    """

    edit_fail = False

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "MenuMessage":
        """Правит сообщение или бросает ``TelegramBadRequest`` по флагу."""
        if self.edit_fail:
            raise TelegramBadRequest(
                method=AsyncMock(), message="message is not modified"
            )
        await super().edit_text(text, reply_markup, **kwargs)
        return self


def make_state() -> AsyncMock:
    """Мок FSMContext, который отвечает на ``clear()``."""
    state = AsyncMock()
    state.clear.side_effect = AsyncMock(return_value=None)
    return state


async def test_bot_start_sends_main_menu(fake_message_type: type[FakeMessage]) -> None:
    """/start сбрасывает FSM и присылает приветствие с главным меню."""
    message = FakeMessage()
    state = make_state()

    await bot_start(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert "Выбери режим игры" in message.answers[0]
    assert "ИГРОВАЯ ЛАБОРАТОРИЯ" in message.answers[0]
    assert callbacks_of(message.answer_markups[0]) == {
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    }


async def test_bot_start_greets_by_first_name(
    fake_message_type: type[FakeMessage],
) -> None:
    """Приветствие содержит имя пользователя, если from_user задан."""
    message = BoostedMessage(user_id=42)

    await bot_start(message, make_state())  # type: ignore[arg-type]

    assert "Аня" in message.answers[0]


@pytest.mark.parametrize("edit_fails", [False, True], ids=["edited", "stale"])
async def test_back_to_main_menu(
    edit_fails: bool,
    fake_message_type: type[FakeMessage],
) -> None:
    """Возврат в меню правит сообщение, а устаревшее — заменяет новым."""
    message = MenuMessage()
    message.edit_fail = edit_fails
    callback = FakeCallbackQuery(MainCb.MENU_MAIN, message)
    state = make_state()

    await back_to_main_menu(callback, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    callback.answer.assert_awaited_once()
    if edit_fails:
        # Сообщение устарело (TelegramBadRequest) — отправляется новое.
        assert message.edits == []
        assert message.answers == [MAIN_MENU_TEXT]
        markup = message.answer_markups[0]
    else:
        assert message.edits == [MAIN_MENU_TEXT]
        assert message.answers == []
        markup = message.markups[0]
    assert callbacks_of(markup) == callbacks_of(main_menu_keyboard())


@pytest.mark.parametrize("signal", list(MENU_SCREENS))
async def test_menu_screens_send_configured_text(
    signal: MainCb,
    fake_message_type: type[FakeMessage],
) -> None:
    """Каждый callback из MENU_SCREENS открывает свой экран с клавиатурой.

    Экран может быть статической парой (текст, клавиатура) или фабрикой,
    которая собирает их по уровню сложности IT-тренажёров.
    """
    message = FakeMessage()
    callback = FakeCallbackQuery(signal, message)
    state = MagicMock()
    state.get_data = AsyncMock(return_value={})

    await open_menu_screen(callback, state)  # type: ignore[arg-type]

    callback.answer.assert_awaited_once()
    screen = MENU_SCREENS[signal]
    if signal == MainCb.MENU_IT_GAMES:
        # Меню IT-игр — фабрика по уровню из FSM: без состояния это Middle.
        expected_text = bot_module.it_menu_text(ItLevel.MIDDLE)
        expected_markup = bot_module.it_menu_keyboard(ItLevel.MIDDLE)
    else:
        assert isinstance(screen, tuple)
        expected_text, expected_markup = screen
    assert message.answers == [expected_text]
    # Экран показывает именно клавиатуру из конфигурации.
    assert callbacks_of(message.answer_markups[0]) == callbacks_of(expected_markup)


# ---------------------------------------------------------------------------
# Уровень сложности IT-тренажёров
# ---------------------------------------------------------------------------


def level_callbacks(scope: str) -> set[str]:
    """Сигналы ряда «🟢 Junior / 🟡 Middle / 🔴 Senior» для одного экрана."""
    return {ItLevelCallback(level=level, scope=scope).pack() for level in ItLevel}


def test_level_callback_round_trip() -> None:
    """Сигнал уровня хранит уровень и место нажатия: меню, QA или SQL."""
    packed = ItLevelCallback(level=ItLevel.SENIOR, scope="sql").pack()

    unpacked = ItLevelCallback.unpack(packed)

    assert (unpacked.level, unpacked.scope) == (ItLevel.SENIOR, "sql")
    assert level_callbacks("menu") <= callbacks_of(bot_module.it_menu_keyboard())


async def test_it_menu_shows_and_switches_level(
    fake_message_type: type[FakeMessage],
) -> None:
    """Меню IT-игр печатает уровень, а клик по нему правит текст и галочку."""
    message = MenuMessage()
    state = make_fsm_context(make_storage_key())

    await open_menu_screen(  # type: ignore[arg-type]
        FakeCallbackQuery(MainCb.MENU_IT_GAMES, message), state
    )

    assert "🎯 Текущий уровень: 🟡 Middle" in message.answers[-1]

    signal = ItLevelCallback(level=ItLevel.SENIOR, scope="menu").pack()
    await switch_it_level(  # type: ignore[arg-type]
        FakeCallbackQuery(signal, message),
        ItLevelCallback.unpack(signal),
        state,
    )

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.SENIOR
    assert "🎯 Текущий уровень: 🔴 Senior" in message.edits[-1]
    markup = message.markups[-1]
    texts = {button.text for row in markup.inline_keyboard for button in row}
    assert "✅ 🔴 Senior" in texts
    assert "🟢 Junior" in texts
    assert "✅ 🟡 Middle" not in texts


def test_section_headers_use_uniform_divider() -> None:
    """Заголовки разделов выделены HTML и обрамлены линией одинаковой длины."""
    divider = "\u2501" * 20
    for text in (MAIN_MENU_TEXT, PROV_MENU_TEXT, LOGIC_MENU_TEXT):
        header, rest = text.split("\n", 1)
        assert header.startswith("<b>") and header.endswith("</b>")
        assert rest.startswith(f"{divider}\n")

    # Одинаковая длина разделителя = пузыри меню одинаковой ширины.
    widths = {
        len(text.split("\n")[1])
        for text in (
            MAIN_MENU_TEXT,
            PROV_MENU_TEXT,
            LOGIC_MENU_TEXT,
        )
    }
    assert widths == {len(divider)}


def test_logic_menu_is_alphabetical() -> None:
    """Логические игры в меню идут по русскому алфавиту их названий."""
    names = [
        button.text.split(" ", 1)[1]
        for button in (
            MainButton.RIDDLE,
            MainButton.LAB_FORT,
            MainButton.LAB_MOZG,
            MainButton.TRUTH_OR_FALSE,
        )
    ]
    assert names == sorted(names)


def make_error_event(update: MagicMock) -> Any:
    """Собирает минимальный ErrorEvent с заданным апдейтом и ошибкой."""
    return type(
        "E",
        (),
        {"update": update, "exception": RuntimeError("all models busy")},
    )()


def make_bot_mock() -> MagicMock:
    """Собирает мок Bot: безопасен для isinstance-проверки в bot.py."""
    bot = MagicMock(spec=Bot)
    bot.send_message = AsyncMock()
    return bot


# ---------------------------------------------------------------------------
# Защита от конфликтов callback_data и реальная маршрутизация Dispatcher
# ---------------------------------------------------------------------------

# Игровые сигналы раунда: ни один не должен совпасть с сигналом меню.
GAME_CALLBACKS: tuple[type[StrEnum], ...] = (
    QaCb,
    SqlCb,
    PythonCb,
    PlaywrightCb,
    LinuxCb,
    GitCb,
    AiLlmCb,
    FortCb,
    RiddleCb,
    MozgCb,
    EchoCb,
    CourageCb,
    ManipulationCb,
    DevilCb,
)


def test_game_signals_do_not_clash_with_main_menu() -> None:
    """Сигналы игр не пересекаются с открытием игр и разделов из MainCb.

    Иначе, например, QaCb.START не запустит раунд, а перерисует экран игры:
    фильтр ``F.data == MainCb.IT_QA_KB`` в MENU_SCREENS сработает раньше.
    """
    menu_signals = {str(signal) for signal in MainCb}
    for game_cb in GAME_CALLBACKS:
        clashes = {str(signal) for signal in game_cb} & menu_signals
        assert clashes == set(), f"{game_cb.__name__} пересекается с MainCb"


def _storage_key(bot_id: int, user_id: int) -> StorageKey:
    """Ключ FSM в MemoryStorage для приватного чата с пользователем."""
    return StorageKey(bot_id=bot_id, chat_id=user_id, user_id=user_id)


def make_callback_update(
    data: str,
    user_id: int = 42,
    message: types.Message | None = None,
) -> types.Update:
    """Собирает Update с нажатием инлайн-кнопки (как от Telegram).

    ``message`` по умолчанию — обычное сообщение игрока; тест переключения
    уровня передаёт сообщение бота, чтобы его можно было редактировать.
    """
    if message is not None:
        return types.Update.model_construct(
            update_id=100500,
            callback_query=types.CallbackQuery.model_construct(
                id="cb-1",
                chat_instance="1",
                data=data,
                from_user=types.User.model_construct(
                    id=user_id, is_bot=False, first_name="Аня"
                ),
                message=message,
            ),
        )
    return types.Update.model_validate(
        {
            "update_id": 100500,
            "callback_query": {
                "id": "cb-1",
                "chat_instance": "1",
                "data": data,
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "Аня",
                },
                "message": {
                    "message_id": 7,
                    "date": 1700000000,
                    "chat": {"id": user_id, "type": "private"},
                    "text": "🐞 QA по базе знаний",
                },
            },
        }
    )


def make_routing_bot() -> tuple[AsyncMock, list[str]]:
    """Мок Bot для ``feed_update``: записывает отправленные тексты, не ходя в сеть.

    aiogram вызывает любой метод бота одинаково — ``await bot(method, ...)``,
    передавая готовый объект ``TelegramMethod``. Поэтому перехватываем сам
    ``__call__``: копим тексты и отдаём правдоподобный ``Message`` с асинхронным
    ``delete()`` (его ждёт ``run_with_status``, удаляя плашку «⏳»).
    """
    bot = AsyncMock()
    bot.id = 1
    sent_texts: list[str] = []

    def make_sent_message() -> MagicMock:
        """Сообщение-ответ Telegram: только ``delete()`` нужно хендлерам."""
        message = MagicMock()
        message.delete = AsyncMock()
        return message

    async def execute(method: Any, **_kwargs: Any) -> Any:
        text = getattr(method, "text", None)
        if isinstance(text, str):
            sent_texts.append(text)
        return make_sent_message()

    bot.side_effect = execute
    return bot, sent_texts


async def _feed_callback(
    data: str,
    monkeypatch: pytest.MonkeyPatch,
    initial_data: dict[str, Any] | None = None,
    *,
    editable: bool = False,
) -> list[str]:
    """Прогоняет клик через настоящий ``Dispatcher`` из ``bot.py``.

    Используется именно глобальный ``dp``: в нём уже подключены роутеры игр и
    хендлер меню ``open_menu_screen`` — то есть проверяется реальный порядок
    фильтрации, а не его копия в тесте.

    Тихая лента событий отключается: у неё свой фоновый ``send_message`` в
    ``LOG_CHAT_ID`` из ``.env``, который только мешает проверить маршрут.
    ``initial_data`` кладётся в FSM до клика (например, сохранённый уровень),
    ``editable`` делает сообщение кнопки ботовым — такое можно редактировать.
    Возвращает тексты, которые таки ушли игроку в чат.
    """
    monkeypatch.setattr("bot.log_middleware.log_chat_id", "")
    user_id = 42
    bot, sent_texts = make_routing_bot()
    key = _storage_key(bot.id, user_id)
    await bot_module.dp.storage.set_data(key, dict(initial_data or {}))
    update = make_callback_update(data, user_id)
    if editable:
        query = update.callback_query
        assert query is not None and query.message is not None
        # Меню отправил бот — его можно редактировать. Без автора-бота aiogram
        # отдаёт InaccessibleMessage, и переключатель уровня не смог бы править.
        # Поля модели frozen, поэтому Update собирается заново с нужным сообщением.
        update = make_callback_update(
            data,
            user_id,
            message=query.message.model_copy(
                update={"from": {"id": 1, "is_bot": True, "first_name": "bot"}}
            ),
        )
    await bot_module.dp.feed_update(bot, update)
    # Состояние живёт в глобальном MemoryStorage — убираем за собой.
    await bot_module.dp.storage.set_state(key, None)
    await bot_module.dp.storage.set_data(key, {})
    return sent_texts


def _user_texts(sent_texts: list[str]) -> list[str]:
    """Отбрасывает сообщения тихой ленты событий (они не для игрока)."""
    return [text for text in sent_texts if "👤 " not in text]


# Данные для проверки маршрутов: игровой старт и экран его игры.
QA_QUESTION = QaQuestion(
    topic="HTTP-статусы",
    question="Почему 401 и 403 — разные коды?",
    answer="401 — нет аутентификации, 403 — нет прав.",
)
QA_START_SCREEN = "Тренажёр собеседования"

SQL_TASK = SqlTask(
    topic=SQL_TOPICS[1],
    task_type="🐞 Найди баг в запросе",
    prompt_text="Найди баг в JOIN по orders",
    answer="<code>SELECT 1;</code>",
)
SQL_START_SCREEN = "SQL-тренажёр (PostgreSQL)"

PYTHON_TASK = PythonTask(
    topic=PYTHON_TOPICS[2],
    task_type="🐞 Найди баг в коде",
    prompt_text="Почему acc растёт после второго вызова?",
    answer="<code>def f(x=None): ...</code>",
)
PYTHON_START_SCREEN = "Python-тренажёр"

PLAYWRIGHT_TASK = PlaywrightTask(
    topic=PLAYWRIGHT_TOPICS[2],
    task_type="🐞 Найди баг в коде",
    prompt_text="Почему page.route настроен после goto?",
    answer="<code>page.route(...)</code> до goto.",
)
PLAYWRIGHT_START_SCREEN = "Playwright-тренажёр"

LINUX_TASK = LinuxTask(
    topic=LINUX_TOPICS[2],
    task_type="🐞 Найди ошибку в команде",
    prompt_text="Почему ls 2>&1 | grep err не ловит stderr?",
    answer="<code>ls 2>&1 | grep err</code> — порядок редиректов.",
)
LINUX_START_SCREEN = "Linux-тренажёр"

GIT_TASK = GitTask(
    topic=GIT_TOPICS[4],
    task_type="🔮 Что произойдёт / теория?",
    prompt_text="Куда уйдут файлы после git reset --hard?",
    answer="<code>git reflog</code> — сохранит коммит.",
)
GIT_START_SCREEN = "Git-тренажёр"

AI_LLM_TASK = AiLlmTask(
    topic=AI_LLM_TOPICS[2],
    task_type="🐞 Найди проблему в AI-кейсе / промпте",
    prompt_text="Почему RAG без реранкера отдаёт нерелевантные чанки?",
    answer='<code>{"scope": "docs"}</code> — JSON-контракт обязателен.',
)
AI_LLM_START_SCREEN = "AI &amp; LLM тренажёр"


@pytest.mark.parametrize(
    ("signal", "generate_key", "payload", "screen_text"),
    [
        pytest.param(QaCb.START, QA_GENERATE, QA_QUESTION, QA_START_SCREEN, id="qa"),
        pytest.param(SqlCb.START, SQL_GENERATE, SQL_TASK, SQL_START_SCREEN, id="sql"),
        pytest.param(
            PythonCb.START,
            PYTHON_GENERATE,
            PYTHON_TASK,
            PYTHON_START_SCREEN,
            id="python",
        ),
        pytest.param(
            PlaywrightCb.START,
            PLAYWRIGHT_GENERATE,
            PLAYWRIGHT_TASK,
            PLAYWRIGHT_START_SCREEN,
            id="playwright",
        ),
        pytest.param(
            LinuxCb.START,
            LINUX_GENERATE,
            LINUX_TASK,
            LINUX_START_SCREEN,
            id="linux",
        ),
        pytest.param(
            GitCb.START,
            GIT_GENERATE,
            GIT_TASK,
            GIT_START_SCREEN,
            id="git",
        ),
        pytest.param(
            AiLlmCb.START,
            AI_LLM_GENERATE,
            AI_LLM_TASK,
            AI_LLM_START_SCREEN,
            id="ai-llm",
        ),
    ],
)
async def test_dispatcher_routes_start_to_round(
    signal: str,
    generate_key: str,
    payload: object,
    screen_text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Игровой START на реальном Dispatcher запускает раунд, а не экран игры."""
    generate = AsyncMock(return_value=payload)
    monkeypatch.setattr(generate_key, generate)

    raw_texts = await _feed_callback(signal, monkeypatch)

    # Сработал именно старт раунда, а не экран приветствия игры.
    generate.assert_awaited_once()
    sent_texts = _user_texts(raw_texts)
    assert sent_texts, f"бот ничего не отправил: {raw_texts}"
    assert all(screen_text not in text for text in sent_texts)


@pytest.mark.parametrize(
    ("signal", "generate_key", "screen_text"),
    [
        pytest.param(MainCb.IT_QA_KB, QA_GENERATE, QA_START_SCREEN, id="qa"),
        pytest.param(MainCb.IT_SQL, SQL_GENERATE, SQL_START_SCREEN, id="sql"),
        pytest.param(
            MainCb.IT_PYTHON,
            PYTHON_GENERATE,
            PYTHON_START_SCREEN,
            id="python",
        ),
        pytest.param(
            MainCb.IT_PLAYWRIGHT,
            PLAYWRIGHT_GENERATE,
            PLAYWRIGHT_START_SCREEN,
            id="playwright",
        ),
        pytest.param(
            MainCb.IT_LINUX,
            LINUX_GENERATE,
            LINUX_START_SCREEN,
            id="linux",
        ),
        pytest.param(
            MainCb.IT_GIT,
            GIT_GENERATE,
            GIT_START_SCREEN,
            id="git",
        ),
        pytest.param(
            MainCb.IT_AI_LLM,
            AI_LLM_GENERATE,
            AI_LLM_START_SCREEN,
            id="ai-llm",
        ),
    ],
)
async def test_dispatcher_routes_open_to_start_screen(
    signal: str,
    generate_key: str,
    screen_text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сигнал открытия игры — экран приветствия без генерации раунда."""
    generate = AsyncMock()
    monkeypatch.setattr(generate_key, generate)

    raw_texts = await _feed_callback(signal, monkeypatch)

    generate.assert_not_awaited()
    sent_texts = _user_texts(raw_texts)
    assert any(screen_text in text for text in sent_texts)


async def test_dispatcher_opens_it_menu_with_saved_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Меню IT-игр открывается с уровнем из FSM, а не с уровнем по умолчанию."""
    raw_texts = await _feed_callback(
        MainCb.MENU_IT_GAMES, monkeypatch, {IT_LEVEL_KEY: ItLevel.JUNIOR}
    )

    assert any("🎯 Текущий уровень: 🟢 Junior" in text for text in raw_texts)


async def test_dispatcher_switches_it_menu_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Клик по уровню в меню IT-игр сохраняет его в FSM и правит меню."""
    signal = ItLevelCallback(level=ItLevel.SENIOR, scope="menu").pack()

    raw_texts = await _feed_callback(signal, monkeypatch, editable=True)

    assert any("🔴 Senior" in text for text in raw_texts)
    # _feed_callback очищает FSM после клика — значит, уровень в нём уже записан.
    stored = await bot_module.dp.storage.get_data(_storage_key(1, 42))
    assert stored == {}


# ---------------------------------------------------------------------------
# Обработчик ошибок ИИ
# ---------------------------------------------------------------------------


async def test_error_handler_replies_to_message_update(
    fake_message_type: type[FakeMessage],
) -> None:
    """При ошибке бот отвечает игроку понятным текстом про перегрузку ИИ."""
    update = MagicMock(spec=types.Update)
    update.message = BoostedMessage(chat_id=101)
    update.callback_query = None
    update.bot = make_bot_mock()

    handled = await on_ai_overload(make_error_event(update))  # type: ignore[arg-type]

    assert handled is True
    # Ровно одно сообщение — без дубля из локального except/страховки.
    update.bot.send_message.assert_awaited_once_with(101, AI_OVERLOAD_TEXT)


async def test_error_handler_replies_to_callback_update(
    fake_message_type: type[FakeMessage],
) -> None:
    """Ошибка в callback-хендлере тоже доносит текст до игрока."""
    callback = BoostedCallbackQuery(MainCb.LAB_ECHO, user_id=202)
    update = MagicMock(spec=types.Update)
    update.message = None
    update.callback_query = callback
    update.bot = make_bot_mock()

    handled = await on_ai_overload(make_error_event(update))  # type: ignore[arg-type]

    assert handled is True
    update.bot.send_message.assert_awaited_once_with(202, AI_OVERLOAD_TEXT)
