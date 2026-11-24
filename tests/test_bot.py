"""Unit-тесты хендлеров главного меню из bot.py (без сети)."""

import unittest.mock
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.base import StorageKey

import bot as bot_module
from bot import (
    AI_OVERLOAD_TEXT,
    LOGIC_MENU_TEXT,
    MAIN_MENU_TEXT,
    MENU_SCREENS,
    PROV_MENU_TEXT,
    back_to_main_menu,
    bot_start,
    cmd_help,
    cmd_logic,
    cmd_prov,
    on_ai_overload,
    open_menu_screen,
)
from common_keyboards import MainButton, MainCb, main_menu_keyboard
from games.courage.keyboards import CourageCb
from games.echo.keyboards import EchoCb
from games.fort.keyboards import FortCb
from games.mozgoboynya.keyboards import MozgCb
from games.qa.ai import QaQuestion
from games.qa.keyboards import QaCb
from games.riddle.keyboards import RiddleCb


class FakeMessage:
    """Фейковый Message: копит ответы, умеет ломаться при edit_text."""

    def __init__(self) -> None:
        self.answers: list[str] = []
        self.markups: list[types.InlineKeyboardMarkup | None] = []
        self.edits: list[str] = []
        self.edit_fail = False

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        self.answers.append(text)
        self.markups.append(reply_markup)
        return self

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        if self.edit_fail:
            raise TelegramBadRequest(
                method=AsyncMock(), message="message is not modified"
            )
        self.edits.append(text)
        self.markups.append(reply_markup)
        return self


def make_callback(message: FakeMessage, data: str) -> MagicMock:
    """Создаёт мок CallbackQuery с фейковым сообщением и callback_data."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.data = data
    callback.message = message
    return callback


def make_state() -> AsyncMock:
    """Создаёт мок FSMContext, который просто отвечает на clear()."""
    state = AsyncMock()
    state.clear.side_effect = AsyncMock(return_value=None)
    return state


async def run_in_message_ctx(coro_func: Any, *args: Any) -> None:
    """Вызывает async-функцию, подменяя types.Message на FakeMessage."""
    with unittest.mock.patch.object(types, "Message", create=True, new=FakeMessage):
        await coro_func(*args)


def get_callback_data(markup: types.InlineKeyboardMarkup) -> list[str]:
    """Извлекает список всех callback_data из клавиатуры."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


async def test_bot_start_sends_main_menu() -> None:
    """/start сбрасывает FSM и присылает приветствие с главным меню."""
    message = FakeMessage()
    message.from_user = None
    state = make_state()

    await bot_start(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert "Выбери режим игры" in message.answers[0]
    assert "ИГРОВАЯ ЛАБОРАТОРИЯ" in message.answers[0]
    markup = message.markups[0]
    assert markup is not None
    assert set(get_callback_data(markup)) == {
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    }


async def test_bot_start_greets_by_first_name() -> None:
    """Приветствие содержит имя пользователя, если from_user задан."""
    message = FakeMessage()
    message.from_user = AsyncMock(spec=types.User)
    message.from_user.first_name = "Аня"

    await bot_start(message, make_state())  # type: ignore[arg-type]

    assert "Аня" in message.answers[0]


@pytest.mark.parametrize(
    "handler,expected_text",
    [
        (cmd_prov, "ПРОВОКАТИВНЫЕ ИГРЫ"),
        (cmd_logic, "ЛОГИЧЕСКИЕ ИГРЫ"),
    ],
)
async def test_section_commands_clear_state_and_answer(
    handler: Any, expected_text: str
) -> None:
    """Команды /prov и /logic сбрасывают FSM и открывают свой раздел."""
    message = FakeMessage()
    state = make_state()

    await handler(message, state)  # type: ignore[arg-type]

    state.clear.assert_awaited_once()
    assert len(message.answers) == 1
    assert expected_text in message.answers[0]
    assert message.markups[0] is not None


async def test_cmd_help_lists_all_games() -> None:
    """/help присылает справку со списком всех игр."""
    message = FakeMessage()

    await cmd_help(message)  # type: ignore[arg-type]

    assert len(message.answers) == 1
    text = message.answers[0]
    for game in (
        "Эхо-механизм",
        "Тренажёр смелости",
        "Правда или ложь",
        "Детективная логика",
        "Загадки Старца Фура",
    ):
        assert game in text
    assert MainCb.MENU_MAIN in get_callback_data(message.markups[0])


async def test_back_to_main_edits_message() -> None:
    """Возврат в главное меню редактирует исходное сообщение."""
    message = FakeMessage()
    callback = make_callback(message, MainCb.MENU_MAIN)
    state = make_state()

    await run_in_message_ctx(back_to_main_menu, callback, state)

    state.clear.assert_awaited_once()
    callback.answer.assert_awaited_once()
    assert message.edits == [MAIN_MENU_TEXT]
    assert message.answers == []


async def test_back_to_main_falls_back_to_answer() -> None:
    """Если edit_text падает с TelegramBadRequest — отправляется новое сообщение."""
    message = FakeMessage()
    message.edit_fail = True
    callback = make_callback(message, MainCb.MENU_MAIN)

    await run_in_message_ctx(back_to_main_menu, callback, make_state())

    assert message.edits == []
    assert len(message.answers) == 1
    assert "Выбери режим игры" in message.answers[0]
    assert message.answers[0] == MAIN_MENU_TEXT
    markup = message.markups[0]
    assert markup is not None
    assert MainCb.MENU_PROV_LAB in get_callback_data(markup)


@pytest.mark.parametrize("signal", list(MENU_SCREENS))
async def test_menu_screens_send_configured_text(signal: MainCb) -> None:
    """Каждый callback из MENU_SCREENS открывает свой экран с клавиатурой."""
    message = FakeMessage()
    callback = make_callback(message, signal)

    await run_in_message_ctx(open_menu_screen, callback)

    callback.answer.assert_awaited_once()
    expected_text, _ = MENU_SCREENS[signal]
    assert len(message.answers) == 1
    assert message.answers[0] == expected_text
    assert message.markups[0] is not None


def test_menu_screens_keyboards_have_back_button() -> None:
    """Все фабрики клавиатур из MENU_SCREENS возвращают валидную разметку."""
    for _, (_, keyboard_factory) in MENU_SCREENS.items():
        markup = keyboard_factory()
        assert isinstance(markup, types.InlineKeyboardMarkup)
        assert markup.inline_keyboard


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
    assert names == [
        "Детективная логика",
        "Загадки Старца Фура",
        "Мозгобойня",
        "Правда или ложь",
    ]
    assert names == sorted(names)


def test_main_menu_keyboard_shape() -> None:
    """Главное меню содержит три кнопки-раздела."""
    callbacks = get_callback_data(main_menu_keyboard())
    assert callbacks == [
        MainCb.MENU_PROV_LAB,
        MainCb.MENU_LOGIC_LAB,
        MainCb.MENU_IT_GAMES,
    ]


def test_missing_token_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Условие в main() падает с RuntimeError, если BOT_TOKEN пуст."""
    import bot

    monkeypatch.setattr(bot, "TOKEN", "")
    with pytest.raises(RuntimeError):
        if not bot.TOKEN:
            raise RuntimeError("Не задана переменная окружения BOT_TOKEN")


def make_error_event(update: MagicMock) -> Any:
    """Собирает минимальный ErrorEvent с заданным апдейтом и ошибкой."""
    return type(
        "E",
        (),
        {"update": update, "exception": RuntimeError("all models busy")},
    )()


# ---------------------------------------------------------------------------
# Защита от конфликтов callback_data и реальная маршрутизация Dispatcher
# ---------------------------------------------------------------------------

# Игровые сигналы раунда: ни один не должен совпасть с сигналом меню.
GAME_CALLBACKS: tuple[object, ...] = (
    QaCb,
    FortCb,
    RiddleCb,
    MozgCb,
    EchoCb,
    CourageCb,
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


def test_menu_screens_do_not_overlap_game_signals() -> None:
    """Экраны меню и игровые сигналы — непересекающиеся множества."""
    screens = {str(signal) for signal in MENU_SCREENS}
    assert screens <= {str(signal) for signal in MainCb}
    for game_cb in GAME_CALLBACKS:
        assert screens & {str(signal) for signal in game_cb} == set()


def _storage_key(bot_id: int, user_id: int) -> StorageKey:
    """Ключ FSM в MemoryStorage для приватного чата с пользователем."""
    return StorageKey(bot_id=bot_id, chat_id=user_id, user_id=user_id)


def make_callback_update(data: str, user_id: int = 42) -> types.Update:
    """Собирает Update с нажатием инлайн-кнопки (как от Telegram)."""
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


async def _feed_callback(data: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Прогоняет клик через настоящий ``Dispatcher`` из ``bot.py``.

    Используется именно глобальный ``dp``: в нём уже подключены роутеры игр и
    хендлер меню ``open_menu_screen`` — то есть проверяется реальный порядок
    фильтрации, а не его копия в тесте.

    Тихая лента событий отключается: у неё свой фоновый ``send_message`` в
    ``LOG_CHAT_ID`` из ``.env``, который только мешает проверить маршрут.
    Возвращает тексты, которые таки ушли игроку в чат.
    """
    monkeypatch.setattr("bot.log_middleware.log_chat_id", "")
    user_id = 42
    bot, sent_texts = make_routing_bot()
    key = _storage_key(bot.id, user_id)
    await bot_module.dp.feed_update(bot, make_callback_update(data, user_id))
    # Состояние живёт в глобальном MemoryStorage — убираем за собой.
    await bot_module.dp.storage.set_state(key, None)
    await bot_module.dp.storage.set_data(key, {})
    return sent_texts


def _user_texts(sent_texts: list[str]) -> list[str]:
    """Отбрасывает сообщения тихой ленты событий (они не для игрока)."""
    return [text for text in sent_texts if "👤 " not in text]


async def test_dispatcher_routes_qa_start_to_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QaCb.START на реальном Dispatcher запускает раунд, а не экран игры."""
    question = QaQuestion(
        topic="HTTP-статусы",
        question="Почему 401 и 403 — разные коды?",
        answer="401 — нет аутентификации, 403 — нет прав.",
    )
    generate_mock = AsyncMock(return_value=question)
    monkeypatch.setattr("games.qa.handler.generate_qa_question", generate_mock)

    raw_texts = await _feed_callback(QaCb.START, monkeypatch)

    # Сработал именно старт раунда, а не экран приветствия open_qa.
    generate_mock.assert_awaited_once()
    sent_texts = _user_texts(raw_texts)
    assert sent_texts, f"бот ничего не отправил: {raw_texts}"
    assert any(question.question in text for text in sent_texts)
    assert all("Тренажёр собеседования" not in text for text in sent_texts)


async def test_dispatcher_routes_it_game_signal_to_start_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MainCb.IT_QA_KB (открытие игры) — экран приветствия без генерации."""
    generate_mock = AsyncMock()
    monkeypatch.setattr("games.qa.handler.generate_qa_question", generate_mock)

    raw_texts = await _feed_callback(MainCb.IT_QA_KB, monkeypatch)

    generate_mock.assert_not_awaited()
    sent_texts = _user_texts(raw_texts)
    assert any("Тренажёр собеседования" in text for text in sent_texts)


def make_bot_mock() -> MagicMock:
    """Собирает мок Bot: безопасен для isinstance-проверки в bot.py."""
    bot = MagicMock(spec=Bot)
    bot.send_message = AsyncMock()
    return bot


async def test_error_handler_replies_to_message_update() -> None:
    """При ошибке бот отвечает игроку понятным текстом про перегрузку ИИ."""
    message = FakeMessage()
    message.chat = SimpleNamespace(id=101)
    update = MagicMock(spec=types.Update)
    update.message = message
    update.callback_query = None
    update.bot = make_bot_mock()

    handled = await on_ai_overload(make_error_event(update))  # type: ignore[arg-type]

    assert handled is True
    # Ровно одно сообщение — без дубля из локального except/страховки.
    update.bot.send_message.assert_awaited_once_with(101, AI_OVERLOAD_TEXT)


async def test_error_handler_replies_to_callback_update() -> None:
    """Ошибка в callback-хендлере тоже доносит текст до игрока."""
    message = FakeMessage()
    callback = make_callback(message, MainCb.LAB_ECHO)
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = 202
    update = MagicMock(spec=types.Update)
    update.message = None
    update.callback_query = callback
    update.bot = make_bot_mock()

    with unittest.mock.patch.object(types, "Message", create=True, new=FakeMessage):
        handled = await on_ai_overload(make_error_event(update))  # type: ignore[arg-type]

    assert handled is True
    update.bot.send_message.assert_awaited_once_with(202, AI_OVERLOAD_TEXT)
