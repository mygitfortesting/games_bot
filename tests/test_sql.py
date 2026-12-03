"""Тесты игры «🗄 SQL-тренажёр»: модели JSON, клавиатуры, темы и копилка."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
    make_callback_query,
    message_of,
    patched_callback_answer,
    texts_of,
)

from common_keyboards import MainButton, MainCb, it_menu_keyboard
from games.sql import handler as sql_handler
from games.sql.ai import (
    SQL_TASK_TYPES,
    SQL_TOPICS,
    SqlTask,
    SqlVerdict,
    verdict_label,
)
from games.sql.handler import sql_router
from games.sql.keyboards import (
    SqlButton,
    SqlCb,
    SqlTopicCallback,
    saved_button,
    sql_finished_kb,
    sql_solving_kb,
    sql_topics_kb,
)


def test_sql_topics_cover_all_six_areas() -> None:
    """Шесть тем тренажёра заданы и уникальны."""
    assert len(SQL_TOPICS) == 6
    assert len(set(SQL_TOPICS)) == 6
    assert SQL_TOPICS[-1] == "Поиск багов в SQL-запросах"


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(SqlVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(SqlVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(SqlVerdict(False, False, "ok")).startswith("❌")


def test_sql_buttons_declare_required_texts() -> None:
    """Все обязательные кнопки раунда объявлены и ведут на свои сигналы."""
    assert {
        SqlButton.START.text,
        SqlButton.TOPICS.text,
        SqlButton.RULES.text,
        SqlButton.SHOW_ANSWER.text,
        SqlButton.NEXT_IN_TOPIC.text,
        SqlButton.SAVE.text,
        SqlButton.BACK_TO_SQL_MENU.text,
    } <= {button.text for button in SqlButton}
    # «🗄 SQL-тренажёр» открывается сигналом меню, а не стартом раунда.
    assert MainButton.IT_SQL.cb == MainCb.IT_SQL
    assert SqlButton.START.cb == SqlCb.START != MainCb.IT_SQL
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES
    # Возврат в меню игры — строковый сигнал, а не кортеж из MainButton.
    assert SqlButton.BACK_TO_SQL_MENU.cb == MainCb.IT_SQL
    assert SqlButton.BACK_TO_SQL_MENU.cb == MainButton.IT_SQL.cb
    assert not SqlButton.BACK_TO_SQL_MENU.cb.startswith("(")


def test_it_menu_lists_qa_then_sql() -> None:
    """Раздел IT-игр: QA по базе знаний, затем SQL-тренажёр (по алфавиту)."""
    rows = [
        [button.text for button in row] for row in it_menu_keyboard().inline_keyboard
    ]

    assert rows == [
        [MainButton.IT_QA.text, MainButton.IT_SQL.text],
        [MainButton.BACK_TO_MAIN.text],
    ]
    assert callbacks_of(it_menu_keyboard()) == {
        MainCb.IT_QA_KB,
        MainCb.IT_SQL,
        MainCb.MENU_MAIN,
    }


def test_sql_finished_kb_hides_save_button_for_players() -> None:
    """У обычного игрока кнопки копилки нет, навигация сохранена."""
    callbacks = callbacks_of(sql_finished_kb())

    assert SqlCb.SAVE not in callbacks
    assert {SqlCb.START, SqlCb.TOPICS, MainCb.IT_SQL} <= callbacks


def test_sql_finished_kb_shows_save_button_for_admin() -> None:
    """Владельцу доступна копилка, а в закреплённой теме — «➡️ Ещё по теме»."""
    admin_markup = sql_finished_kb(can_save=True)
    assert callbacks_of(admin_markup) == {
        SqlCb.SAVE,
        SqlCb.START,
        SqlCb.TOPICS,
        MainCb.IT_SQL,
    }
    assert SqlButton.SAVE.text in texts_of(admin_markup)

    in_topic_callbacks = callbacks_of(sql_finished_kb(can_save=True, in_topic=True))
    assert in_topic_callbacks == {
        SqlCb.SAVE,
        SqlCb.NEXT,
        SqlCb.START,
        SqlCb.TOPICS,
        MainCb.IT_SQL,
    }
    # Повторно отправленная задача помечает кнопку как «✅ Сохранено».
    saved_markup = sql_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(admin_markup)
    assert saved_button(SqlCb.SAVE).text in texts_of(saved_markup)
    assert SqlButton.SAVE.text not in texts_of(saved_markup)


def test_sql_solving_kb_adds_next_only_in_topic() -> None:
    """«➡️ Ещё по теме» появляется только в закреплённой теме."""
    assert callbacks_of(sql_solving_kb()) == {
        SqlCb.SHOW_ANSWER,
        SqlCb.START,
        MainCb.IT_SQL,
    }
    assert callbacks_of(sql_solving_kb(in_topic=True)) == {
        SqlCb.SHOW_ANSWER,
        SqlCb.NEXT,
        SqlCb.START,
        MainCb.IT_SQL,
    }


def test_sql_topics_kb_numbers_topics_and_adds_navigation() -> None:
    """Клавиатура тем: номера по лимиту 8 в ряд, снизу навигация."""
    markup = sql_topics_kb(len(SQL_TOPICS))
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    assert rows == [
        ["1", "2", "3", "4", "5", "6"],
        [SqlButton.START.text],
        [SqlButton.BACK_TO_SQL_MENU.text],
    ]
    assert callbacks_of(markup) == {
        *(SqlTopicCallback(index=index).pack() for index in range(len(SQL_TOPICS))),
        SqlCb.START,
        MainCb.IT_SQL,
    }


async def test_choose_topic_sends_numbered_list(
    fsm_state: FSMContext,
    event_router: EventRouter,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список тем SQL_TOPICS."""
    pressed = await event_router.callback(sql_router, SqlCb.TOPICS, fsm_state)

    data = await fsm_state.get_data()
    assert data[sql_handler.TOPICS_KEY] == list(SQL_TOPICS)
    text = pressed.message.answers[-1]
    assert "1. " in text and SQL_TOPICS[0] in text
    # Темы выбираются только из SQL_TOPICS: список на 6 номеров.
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        sql_topics_kb(len(SQL_TOPICS))
    )


async def test_start_topic_task_pins_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер темы превращается в тему тренажёра и закрепляет её в FSM."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    stub.value("games.sql.handler._ask_task", fake_ask_task)
    state = fsm_context({sql_handler.TOPICS_KEY: list(SQL_TOPICS)})

    await event_router.callback(sql_router, SqlTopicCallback(index=3).pack(), state)

    assert asked == [SQL_TOPICS[3]]
    assert (await state.get_data())[sql_handler.PINNED_TOPIC_KEY] == SQL_TOPICS[3]


async def test_start_topic_task_rejects_stale_index(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер вне сохранённого списка не запускает задачу."""
    asked: list[str | None] = []

    async def fake_ask_task(
        *_args: object,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    stub.value("games.sql.handler._ask_task", fake_ask_task)
    state = fsm_context({sql_handler.TOPICS_KEY: []})

    pressed = await event_router.callback(
        sql_router, SqlTopicCallback(index=9).pack(), state
    )

    assert asked == []
    assert "Тема не найдена" in pressed.message.answers[-1]


async def test_next_task_stays_in_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«➡️ Ещё по теме» берёт тему из закрепления, а не случайную."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    stub.value("games.sql.handler._ask_task", fake_ask_task)
    state = fsm_context({sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[2]})

    await event_router.callback(sql_router, SqlCb.NEXT, state)

    assert asked == [SQL_TOPICS[2]]


async def test_start_round_clears_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«🎲 Случайная задача» сбрасывает закреплённую тему."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    stub.value("games.sql.handler._ask_task", fake_ask_task)
    state = fsm_context({sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[0]})

    await event_router.callback(sql_router, SqlCb.START, state)

    assert (await state.get_data())[sql_handler.PINNED_TOPIC_KEY] is None
    assert asked == [None]


async def test_ask_task_excludes_previous_tasks(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    fake_message_type: type[FakeMessage],
) -> None:
    """Раунд передаёт историю прошлых условий в exclude_tasks."""
    captured: dict[str, list[str]] = {}

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
    ) -> SqlTask:
        captured["excluded"] = list(exclude_tasks or [])
        return SqlTask(
            topic=SQL_TOPICS[0],
            task_type=SQL_TASK_TYPES[0],
            prompt_text="Напиши INSERT в таблицу users",
            answer="<code>INSERT INTO users(name) VALUES ('Аня');</code>",
        )

    stub.value("games.sql.handler.generate_sql_task", fake_generate)
    state = fsm_context(
        {
            sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[0],
            sql_handler.TASKS_HISTORY_KEY: ["Старая задача про DELETE"],
        }
    )
    callback = make_callback_query(SqlCb.START, FakeMessage())

    await sql_handler._ask_task(callback, state, topic=SQL_TOPICS[0])

    assert captured["excluded"] == ["Старая задача про DELETE"]
    data = await state.get_data()
    assert data[sql_handler.TASKS_HISTORY_KEY] == [
        "Старая задача про DELETE",
        "Напиши INSERT в таблицу users",
    ]
    assert callbacks_of(message_of(callback).answer_markups[-1]) == {
        SqlCb.SHOW_ANSWER,
        SqlCb.NEXT,
        SqlCb.START,
        MainCb.IT_SQL,
    }


# Данные раунда в FSM для проверки карточки копилки.
ROUND_DATA: dict[str, str] = {
    "topic": SQL_TOPICS[1],
    "task_type": SQL_TASK_TYPES[1],
    "prompt_text": "Найди баг: SELECT ... WHERE u.id IS NULL",
    "answer": "<code>SELECT ...</code> В чём баг: условие в WHERE.",
    "model_name": "primary/test-model",
}


def _make_save_callback(user_id: int) -> MagicMock:
    """Мок нажатия «💾 В копилку»: свой бот, сообщение и ответ колбэка."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = user_id
    callback.bot = MagicMock()
    callback.bot.send_message = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.edit_reply_markup = AsyncMock()
    return callback


async def test_save_sql_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)
    state = fsm_context()

    await sql_handler.save_sql_card(callback, state)

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_sql_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)
    state = fsm_context()

    await sql_handler.save_sql_card(callback, state)

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        sql_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )


async def test_save_sql_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с тегом #sql_база и разбором ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            sql_handler.ROUND_KEY: ROUND_DATA,
            sql_handler.REVIEW_KEY: "Не хватило обработки NULL.",
        }
    )

    await sql_handler.save_sql_card(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["disable_notification"] is True
    card: str = kwargs["text"]
    assert card.startswith("#sql_база")
    assert ROUND_DATA["topic"] in card
    assert ROUND_DATA["prompt_text"] in card
    assert ROUND_DATA["answer"] in card
    assert "Разбор ответа ИИ" in card
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(SqlCb.SAVE).text in texts_of(saved_markup)
    assert SqlButton.SAVE.text not in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


# Эталон с символами `<` и `>`: раньше такие сообщения роняли отправку с
# TelegramBadRequest: can't parse entities.
TRICKY_REFERENCE = (
    "<code>SELECT * FROM users WHERE age > 18 AND id <> 0;</code> "
    "Разбор: NULL и id < 0 не попадут в выборку."
)


async def test_show_reference_escapes_comparison_operators(
    fsm_context: FsmContextFactory,
    fake_message_type: type[FakeMessage],
) -> None:
    """«📖 Показать эталон» экранирует `<` и `>`, но не теряет `<code>`."""
    round_data = {
        "topic": SQL_TOPICS[0],
        "task_type": SQL_TASK_TYPES[0],
        "prompt_text": "Выбрать совершеннолетних: age > 18",
        "answer": TRICKY_REFERENCE,
    }
    state = fsm_context({sql_handler.ROUND_KEY: round_data})
    callback = make_callback_query(SqlCb.SHOW_ANSWER, FakeMessage())

    with patched_callback_answer():
        await sql_handler.show_reference(callback, state)

    message = message_of(callback)
    text = message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(sql_finished_kb())
    # Парные теги кода восстановлены, а операторы сравнения экранированы.
    assert "<code>SELECT * FROM users WHERE age &gt; 18" in text
    assert "AND id &lt;&gt; 0;" in text
    assert text.count("<code>") == text.count("</code>")
    # Голых `<` / `>` вне тегов не осталось: разметка не сломается.
    assert "id <" not in text and "age >" not in text


async def test_ask_task_escapes_prompt_text(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    fake_message_type: type[FakeMessage],
) -> None:
    """Условие задачи с `<` и `>` экранируется при показе раунда."""
    task = SqlTask(
        topic=SQL_TOPICS[0],
        task_type=SQL_TASK_TYPES[2],
        prompt_text="Что вернёт: SELECT * FROM t WHERE a <> 1 AND b > 2?",
        answer="<code>SELECT ...</code>",
    )

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
    ) -> SqlTask:
        return task

    stub.value("games.sql.handler.generate_sql_task", fake_generate)
    state = fsm_context()
    callback = make_callback_query(SqlCb.START, FakeMessage())

    await sql_handler._ask_task(callback, state, topic=SQL_TOPICS[0])

    text = message_of(callback).answers[-1]
    assert "WHERE a &lt;&gt; 1 AND b &gt; 2?" in text
    assert "<>" not in text


async def test_save_sql_card_escapes_html_from_llm(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Карточка копилки экранирует `<`/`>` из эталона и разбора ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            sql_handler.ROUND_KEY: {**ROUND_DATA, "answer": TRICKY_REFERENCE},
            sql_handler.REVIEW_KEY: "Сравнение a < b в ответе неверно.",
        }
    )

    await sql_handler.save_sql_card(callback, state)

    card: str = callback.bot.send_message.await_args.kwargs["text"]
    assert "age &gt; 18" in card
    assert "AND id &lt;&gt; 0;" in card
    assert "<code>" in card
    assert "a &lt; b" in card
    # Служебные теги карточки остаются настоящими.
    assert "<b>Эталон:</b>" in card
