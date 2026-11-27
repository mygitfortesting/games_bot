"""Тесты игры «🗄 SQL-тренажёр»: модели JSON, клавиатуры, темы и копилка."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types
from aiogram.fsm.context import FSMContext
from conftest import callbacks_of, texts_of

from common_keyboards import MainButton, MainCb, it_menu_keyboard
from games.sql import ai as sql_ai
from games.sql import handler as sql_handler
from games.sql.ai import (
    SQL_TASK_TYPES,
    SQL_TOPICS,
    SqlTask,
    SqlVerdict,
    check_sql_answer,
    generate_sql_task,
    verdict_label,
)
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


async def test_generate_sql_task_builds_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ LLM превращается в SqlTask с темой, форматом, условием и эталоном."""
    captured: dict[str, str] = {}

    async def fake_ask_ai_json(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, str]:
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return {
            "topic": SQL_TOPICS[1],
            "task_type": "🐞 найди баг",
            "prompt_text": "SELECT ... FROM orders o LEFT JOIN users u ...",
            "answer": "<code>SELECT ...</code> В чём баг: NULL.",
            "_model": "primary/test-model",
        }

    monkeypatch.setattr(sql_ai, "ask_ai_json", fake_ask_ai_json)
    monkeypatch.setattr(sql_ai, "pick_seed_word", lambda: "мост")

    task = await generate_sql_task(SQL_TOPICS[1], exclude_tasks=["старая задача"])

    assert isinstance(task, SqlTask)
    assert task.topic == SQL_TOPICS[1]
    assert task.task_type == SQL_TASK_TYPES[1]
    assert "<code>" in task.answer
    assert task.model_name == "primary/test-model"
    # Диалект PostgreSQL и история задач обязательны в промпте.
    assert "PostgreSQL" in captured["system"]
    assert "PostgreSQL" in captured["user"]
    assert SQL_TOPICS[1] in captured["user"]
    assert "«мост»" in captured["user"]
    assert "СТРОГИЙ ЗАПРЕТ" in captured["user"]


async def test_generate_sql_task_falls_back_to_random_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Неизвестная тема заменяется случайной из SQL_TOPICS."""
    captured: dict[str, str] = {}

    async def fake_ask_ai_json(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, str]:
        captured["user"] = user_prompt
        return {
            "topic": "",
            "task_type": "✍️ напиши",
            "prompt_text": "Схема и условие",
            "answer": "<code>SELECT 1;</code>",
        }

    monkeypatch.setattr(sql_ai, "ask_ai_json", fake_ask_ai_json)

    task = await generate_sql_task("несуществующая тема")

    assert task.topic in SQL_TOPICS
    assert task.task_type == SQL_TASK_TYPES[0]
    assert any(topic in captured["user"] for topic in SQL_TOPICS)


async def test_check_sql_answer_parses_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Флаги вердикта разбираются общим parse_bool, частичный — не верный."""
    monkeypatch.setattr(
        sql_ai,
        "ask_ai_json",
        AsyncMock(
            return_value={
                "is_correct": "false",
                "is_partial": "да",
                "reply": "Верная идея, но NULL не обработан.",
            }
        ),
    )

    verdict = await check_sql_answer(
        task_text="Найди клиентов без заказов",
        reference_answer="<code>SELECT ...</code>",
        user_answer="SELECT * FROM clients",
    )

    assert isinstance(verdict, SqlVerdict)
    assert verdict.is_correct is False
    assert verdict.is_partial is True
    assert verdict.reply == "Верная идея, но NULL не обработан."

    monkeypatch.setattr(
        sql_ai,
        "ask_ai_json",
        AsyncMock(
            return_value={
                "is_correct": True,
                "is_partial": True,
                "reply": "Отлично!",
            }
        ),
    )

    strict = await check_sql_answer("q", "a", "a")
    # Верный ответ не может быть одновременно частичным.
    assert strict.is_correct is True
    assert strict.is_partial is False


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
        [MainButton.QA_KB.text, MainButton.IT_SQL.text],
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


def _make_state(data: dict[str, object]) -> AsyncMock:
    """Мок FSMContext: чтение данных из словаря, запись — в тот же словарь."""
    state = AsyncMock()
    state.get_data.return_value = data

    async def fake_update_data(values: dict[str, object]) -> None:
        data.update(values)

    state.update_data.side_effect = fake_update_data
    return state


def _make_callback() -> MagicMock:
    """Мок нажатия кнопки игры с готовым ответом бота в чат."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.answer = AsyncMock()
    return callback


async def test_choose_topic_sends_numbered_list() -> None:
    """«📚 Выбрать тему» показывает нумерованный список тем SQL_TOPICS."""
    callback = _make_callback()
    state = _make_state({})

    await sql_handler.choose_topic(callback, state)

    callback.answer.assert_awaited_once_with()
    assert (await state.get_data())[sql_handler.TOPICS_KEY] == list(SQL_TOPICS)
    text: str = callback.message.answer.await_args.args[0]
    assert "1. " in text and SQL_TOPICS[0] in text
    assert callback.message.answer.await_args.kwargs["parse_mode"] == "HTML"
    # Темы выбираются только из SQL_TOPICS: список на 6 номеров.
    assert callbacks_of(callback.message.answer.await_args.kwargs["reply_markup"]) == (
        callbacks_of(sql_topics_kb(len(SQL_TOPICS)))
    )
    state.clear.assert_not_awaited()


async def test_start_topic_task_pins_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер темы превращается в тему тренажёра и закрепляет её в FSM."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    monkeypatch.setattr(sql_handler, "_ask_task", fake_ask_task)
    data: dict[str, object] = {sql_handler.TOPICS_KEY: list(SQL_TOPICS)}
    state = _make_state(data)

    await sql_handler.start_topic_task(
        _make_callback(), SqlTopicCallback(index=3), state
    )

    assert asked == [SQL_TOPICS[3]]
    assert data[sql_handler.PINNED_TOPIC_KEY] == SQL_TOPICS[3]


async def test_start_topic_task_rejects_stale_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер вне сохранённого списка не запускает задачу."""
    asked: list[str | None] = []

    async def fake_ask_task(
        *_args: object,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    monkeypatch.setattr(sql_handler, "_ask_task", fake_ask_task)
    callback = _make_callback()
    state = _make_state({sql_handler.TOPICS_KEY: []})

    await sql_handler.start_topic_task(callback, SqlTopicCallback(index=9), state)

    assert asked == []
    callback.message.answer.assert_awaited_once()


async def test_next_task_stays_in_pinned_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«➡️ Ещё по теме» берёт тему из закрепления, а не случайную."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    monkeypatch.setattr(sql_handler, "_ask_task", fake_ask_task)
    state = _make_state({sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[2]})

    await sql_handler.next_sql_task(_make_callback(), state)

    assert asked == [SQL_TOPICS[2]]


async def test_start_round_clears_pinned_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«🎲 Случайная задача» сбрасывает закреплённую тему."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    monkeypatch.setattr(sql_handler, "_ask_task", fake_ask_task)
    data: dict[str, object] = {sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[0]}
    state = _make_state(data)

    await sql_handler.start_sql(_make_callback(), state)

    assert data[sql_handler.PINNED_TOPIC_KEY] is None
    assert asked == [None]


async def test_ask_task_excludes_previous_tasks(
    monkeypatch: pytest.MonkeyPatch,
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

    monkeypatch.setattr(sql_handler, "generate_sql_task", fake_generate)
    callback = _make_callback()
    status_message = MagicMock(spec=types.Message)
    status_message.delete = AsyncMock()
    callback.message.answer.return_value = status_message
    data: dict[str, object] = {
        sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[0],
        sql_handler.TASKS_HISTORY_KEY: ["Старая задача про DELETE"],
    }
    state = _make_state(data)

    await sql_handler._ask_task(callback, state, topic=SQL_TOPICS[0])

    assert captured["excluded"] == ["Старая задача про DELETE"]
    assert data[sql_handler.TASKS_HISTORY_KEY] == [
        "Старая задача про DELETE",
        "Напиши INSERT в таблицу users",
    ]
    answered_markup = callback.message.answer.await_args.kwargs["reply_markup"]
    assert callbacks_of(answered_markup) == {
        SqlCb.SHOW_ANSWER,
        SqlCb.NEXT,
        SqlCb.START,
        MainCb.IT_SQL,
    }
    state.clear.assert_not_awaited()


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
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await sql_handler.save_sql_card(callback, AsyncMock())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_sql_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await sql_handler.save_sql_card(callback, AsyncMock())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        sql_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )


async def test_save_sql_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Владелец отправляет карточку с тегом #sql_база и разбором ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = AsyncMock()
    state.get_data.return_value = {
        sql_handler.ROUND_KEY: ROUND_DATA,
        sql_handler.REVIEW_KEY: "Не хватило обработки NULL.",
    }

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


async def test_show_reference_escapes_comparison_operators() -> None:
    """«📖 Показать эталон» экранирует `<` и `>`, но не теряет `<code>`."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = 42
    callback.message = MagicMock(spec=types.Message)
    callback.message.answer = AsyncMock()
    round_data = {
        "topic": SQL_TOPICS[0],
        "task_type": SQL_TASK_TYPES[0],
        "prompt_text": "Выбрать совершеннолетних: age > 18",
        "answer": TRICKY_REFERENCE,
    }
    state = _make_state({sql_handler.ROUND_KEY: round_data})

    await sql_handler.show_reference(callback, state)

    kwargs = callback.message.answer.await_args.kwargs
    text: str = callback.message.answer.await_args.args[0]
    assert kwargs["parse_mode"] == "HTML"
    # Парные теги кода восстановлены, а операторы сравнения экранированы.
    assert "<code>SELECT * FROM users WHERE age &gt; 18" in text
    assert "AND id &lt;&gt; 0;" in text
    assert "<code>" in text and text.count("<code>") == text.count("</code>")
    # Голых `<` / `>` вне тегов не осталось: разметка не сломается.
    assert "id <" not in text and "age >" not in text


async def test_ask_task_escapes_prompt_text() -> None:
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

    callback = _make_callback()
    status_message = MagicMock(spec=types.Message)
    status_message.delete = AsyncMock()
    callback.message.answer.return_value = status_message
    state = _make_state({})
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sql_handler, "generate_sql_task", fake_generate)
        await sql_handler._ask_task(callback, state, topic=SQL_TOPICS[0])

    text: str = callback.message.answer.await_args.args[0]
    assert "WHERE a &lt;&gt; 1 AND b &gt; 2?" in text
    assert "<>" not in text


async def test_save_sql_card_escapes_html_from_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Карточка копилки экранирует `<`/`>` из эталона и разбора ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = AsyncMock()
    state.get_data.return_value = {
        sql_handler.ROUND_KEY: {**ROUND_DATA, "answer": TRICKY_REFERENCE},
        sql_handler.REVIEW_KEY: "Сравнение a < b в ответе неверно.",
    }

    await sql_handler.save_sql_card(callback, state)

    card: str = callback.bot.send_message.await_args.kwargs["text"]
    assert "age &gt; 18" in card
    assert "AND id &lt;&gt; 0;" in card
    assert "<code>" in card
    assert "a &lt; b" in card
    # Служебные теги карточки остаются настоящими.
    assert "<b>Эталон:</b>" in card
