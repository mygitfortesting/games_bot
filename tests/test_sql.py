"""Тесты игры «🗄 SQL-тренажёр»: клавиатуры, темы через роутер и копилка."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    assert_history_extended,
    callbacks_of,
    texts_of,
)

import games.sql.ai as sql_ai
from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.common import IT_LEVEL_KEY, ItLevel, build_level_hint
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
from games.sql.handler import SqlStates, sql_router
from games.sql.keyboards import (
    SqlButton,
    SqlCb,
    SqlTopicCallback,
    saved_button,
    sql_finished_kb,
    sql_menu_kb,
    sql_solving_kb,
    sql_topics_kb,
)

# Пример задачи и данные раунда в том виде, в каком их сохраняет хендлер.
TASK = SqlTask(
    topic=SQL_TOPICS[0],
    task_type=SQL_TASK_TYPES[0],
    prompt_text="Напиши INSERT в таблицу users",
    answer="<code>INSERT INTO users(name) VALUES ('Аня');</code>",
)
ROUND_DATA: dict[str, str] = {
    "topic": SQL_TOPICS[1],
    "task_type": SQL_TASK_TYPES[1],
    "prompt_text": "Найди баг: SELECT ... WHERE u.id IS NULL",
    "answer": "<code>SELECT ...</code> В чём баг: условие в WHERE.",
    "model_name": "primary/test-model",
}

# Функции модулей, которые подменяются в сценариях.
ASK_TASK = "games.sql.handler._ask_task"
GENERATE = "games.sql.handler.generate_sql_task"
CHECK = "games.sql.handler.check_sql_answer"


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


@pytest.fixture
def router() -> Router:
    """Роутер «SQL-тренажёра»: фильтры ``F.data`` и ``SqlTopicCallback`` как в бою."""
    return sql_router


# ---------------------------------------------------------------------------
# 1. Модели, сигналы и клавиатуры
# ---------------------------------------------------------------------------


def test_sql_topics_cover_all_ten_skills() -> None:
    """Темы тренажёра заданы, уникальны и их десять."""
    assert len(SQL_TOPICS) == 10
    assert len(set(SQL_TOPICS)) == len(SQL_TOPICS)


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(SqlVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(SqlVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(SqlVerdict(False, False, "ok")).startswith("❌")


async def test_generate_sql_task_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Ответ LLM превращается в SqlTask, а тема и история уходят в промпт."""
    client = fake_ai(
        [
            {
                "topic": SQL_TOPICS[0],
                "task_type": SQL_TASK_TYPES[0],
                "prompt_text": "Создай таблицу",
                "answer": "<code>CREATE TABLE t (id int);</code>",
            }
        ],
        model_name="primary/test-model",
    )
    stub.value("games.sql.ai.pick_seed_word", lambda: "мост")

    task = await generate_sql_task(SQL_TOPICS[0], exclude_tasks=["старая задача"])

    call = client.calls[0]
    assert task.prompt_text == "Создай таблицу"
    assert task.model_name == "primary/test-model"
    assert SQL_TOPICS[0] in call.user_prompt
    assert "старая задача" in call.user_prompt
    assert "«мост»" in call.user_prompt


def test_sql_buttons_keep_menu_and_round_signals_apart() -> None:
    """«🗄 SQL-тренажёр» открывается сигналом меню, а не стартом раунда."""
    assert MainButton.IT_SQL.cb == MainCb.IT_SQL
    assert SqlButton.START.cb == SqlCb.START != MainCb.IT_SQL
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES
    # Возврат в меню игры — строковый сигнал, а не кортеж из MainButton.
    assert SqlButton.BACK.cb == MainCb.IT_SQL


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
    """Клавиатура тем: номера тем, снизу старт раунда и меню игры."""
    markup = sql_topics_kb(len(SQL_TOPICS))

    assert callbacks_of(markup) == {
        *(SqlTopicCallback(index=index).pack() for index in range(len(SQL_TOPICS))),
        SqlCb.START,
        MainCb.IT_SQL,
    }


def test_sql_menu_kb_adds_level_row() -> None:
    """Меню SQL содержит ряд уровней с сигналами своего экрана (``sql``)."""
    callbacks = callbacks_of(sql_menu_kb())

    assert {
        ItLevelCallback(level=level, scope="sql").pack() for level in ItLevel
    } <= callbacks
    assert "✅ 🟡 Middle" in texts_of(sql_menu_kb())


# ---------------------------------------------------------------------------
# 2. Уровень сложности: меню игры, переключение, копилка и промпты
# ---------------------------------------------------------------------------


async def test_open_sql_shows_level(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Стартовая карточка SQL показывает сохранённый уровень сложности."""
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    pressed = await event_router.callback(router, MainCb.IT_SQL, state)

    assert "🟢 Junior" in pressed.message.answers[-1]


async def test_switch_sql_level_saves_and_redraws(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Клик по уровню в меню SQL сохраняет его и перерисовывает стартовую карточку."""
    state = fsm_context()
    signal = ItLevelCallback(level=ItLevel.SENIOR, scope="sql").pack()

    pressed = await event_router.callback(router, signal, state)

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.SENIOR
    assert "🔴 Senior" in pressed.message.edits[-1]
    assert "✅ 🔴 Senior" in texts_of(pressed.message.markups[-1])


async def test_ask_task_passes_level_and_shows_it(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Раунд генерирует задачу под сохранённый уровень и подписывает её."""
    levels: list[ItLevel] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> SqlTask:
        levels.append(level)
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(router, SqlCb.START, state)

    assert levels == [ItLevel.SENIOR]
    assert "🎯 🔴 Senior" in pressed.message.answers[-1]


def test_sql_system_prompts_are_level_neutral() -> None:
    """Системные промпты без "Senior" в роли: иначе Junior завышается."""
    for prompt in (sql_ai.SYSTEM_SQL_GEN_PROMPT, sql_ai.SYSTEM_SQL_CHECK_PROMPT):
        assert "Senior" not in prompt

    assert "опытный Backend-разработчик и QA-инженер" in sql_ai.SYSTEM_SQL_GEN_PROMPT
    assert "опытный QA / Backend-ревьюер" in sql_ai.SYSTEM_SQL_CHECK_PROMPT


async def test_ask_task_passes_level_from_fsm(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Генерация задачи получает уровень из ``it_level`` в FSM."""
    levels: list[ItLevel] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> SqlTask:
        levels.append(level)
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    await event_router.callback(router, SqlCb.START, state)

    assert levels == [ItLevel.JUNIOR]


async def test_process_sql_answer_passes_level_from_fsm(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Проверка ответа получает уровень из ``it_level`` в FSM."""
    levels: list[ItLevel] = []

    async def fake_check(
        task_text: str,
        reference_answer: str,
        user_answer: str,
        *,
        temperature: float = 0.2,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> SqlVerdict:
        levels.append(level)
        return SqlVerdict(True, False, "Запрос верный.")

    stub.value(CHECK, fake_check)
    state = fsm_context(
        {
            sql_handler.ROUND_KEY: ROUND_DATA,
            IT_LEVEL_KEY: ItLevel.SENIOR,
        },
        SqlStates.answering,
    )

    await event_router.message(sql_router, "SELECT ...", state)

    assert levels == [ItLevel.SENIOR]


async def test_generate_and_check_sql_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает и в генерацию задачи, и в проверку ответа."""
    client = fake_ai(
        [
            {
                "topic": SQL_TOPICS[0],
                "task_type": SQL_TASK_TYPES[0],
                "prompt_text": "Создай таблицу",
                "answer": "<code>CREATE TABLE t (id int);</code>",
            },
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )

    await generate_sql_task(SQL_TOPICS[0], level=ItLevel.JUNIOR)
    await check_sql_answer(
        task_text="Создай таблицу",
        reference_answer="CREATE TABLE t (id int);",
        user_answer="CREATE TABLE t (id int);",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt


# ---------------------------------------------------------------------------
# 3. Выбор темы и запуск раунда через event_router
# ---------------------------------------------------------------------------


async def test_choose_topic_sends_numbered_list(
    router: Router,
    fsm_state: FSMContext,
    event_router: EventRouter,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список тем SQL_TOPICS."""
    pressed = await event_router.callback(router, SqlCb.TOPICS, fsm_state)

    data = await fsm_state.get_data()
    assert data[sql_handler.TOPICS_KEY] == list(SQL_TOPICS)
    text = pressed.message.answers[-1]
    assert "1. " in text and SQL_TOPICS[0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        sql_topics_kb(len(SQL_TOPICS))
    )


async def test_start_topic_task_pins_topic(
    router: Router,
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

    stub.value(ASK_TASK, fake_ask_task)
    state = fsm_context({sql_handler.TOPICS_KEY: list(SQL_TOPICS)})

    await event_router.callback(router, SqlTopicCallback(index=3).pack(), state)

    assert asked == [SQL_TOPICS[3]]
    assert (await state.get_data())[sql_handler.PINNED_TOPIC_KEY] == SQL_TOPICS[3]


async def test_start_topic_task_rejects_stale_index(
    router: Router,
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

    stub.value(ASK_TASK, fake_ask_task)
    state = fsm_context({sql_handler.TOPICS_KEY: []})

    pressed = await event_router.callback(
        router, SqlTopicCallback(index=9).pack(), state
    )

    assert asked == []
    assert "Тема не найдена" in pressed.message.answers[-1]


async def test_next_and_start_switch_pinned_topic(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«➡️ Ещё по теме» держит закрепление, «🎲 Случайная задача» его сбрасывает."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: types.CallbackQuery,
        state: FSMContext,
        topic: str | None = None,
    ) -> None:
        asked.append(topic)

    stub.value(ASK_TASK, fake_ask_task)
    state = fsm_context({sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[2]})

    await event_router.callback(router, SqlCb.NEXT, state)
    await event_router.callback(router, SqlCb.START, state)

    assert asked == [SQL_TOPICS[2], None]
    assert (await state.get_data())[sql_handler.PINNED_TOPIC_KEY] is None


async def test_ask_task_excludes_previous_tasks(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Раунд передаёт прошлые условия в exclude_tasks и пополняет историю."""
    captured: dict[str, list[str]] = {}

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> SqlTask:
        captured["excluded"] = list(exclude_tasks or [])
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context(
        {
            sql_handler.PINNED_TOPIC_KEY: SQL_TOPICS[0],
            sql_handler.TASKS_HISTORY_KEY: ["Старая задача про DELETE"],
        }
    )

    pressed = await event_router.callback(router, SqlCb.START, state)

    assert captured["excluded"] == ["Старая задача про DELETE"]
    await assert_history_extended(
        state,
        sql_handler.TASKS_HISTORY_KEY,
        ["Старая задача про DELETE"],
        TASK.prompt_text,
    )
    # В закреплённой теме клавиатура ответа предлагает «➡️ Ещё по теме».
    assert callbacks_of(pressed.message.answer_markups[-1]) == {
        SqlCb.SHOW_ANSWER,
        SqlCb.START,
        MainCb.IT_SQL,
    }


# ---------------------------------------------------------------------------
# 4. Копилка и HTML-безопасность
# ---------------------------------------------------------------------------

# Эталон с символами `<` и `>`: раньше такие сообщения роняли отправку с
# TelegramBadRequest: can't parse entities.
TRICKY_REFERENCE = (
    "<code>SELECT * FROM users WHERE age > 18 AND id <> 0;</code> "
    "Разбор: NULL и id < 0 не попадут в выборку."
)


async def test_save_sql_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await sql_handler.save_sql_card(callback, fsm_context())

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

    await sql_handler.save_sql_card(callback, fsm_context())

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
    assert card.startswith(f"{sql_handler.SAVE_CARD_TAG} · {ItLevel.MIDDLE.tag}")
    assert ROUND_DATA["prompt_text"] in card
    assert ROUND_DATA["answer"] in card
    assert "Разбор ответа ИИ" in card
    # Кнопка меняется на «✅ Сохранено», игроку приходит подтверждение.
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(SqlCb.SAVE).text in texts_of(saved_markup)
    assert SqlButton.SAVE.text not in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_show_reference_escapes_comparison_operators(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """«📖 Показать эталон» экранирует `<` и `>`, но не теряет `<code>`."""
    round_data = {**ROUND_DATA, "answer": TRICKY_REFERENCE}
    state = fsm_context({sql_handler.ROUND_KEY: round_data})

    pressed = await event_router.callback(router, SqlCb.SHOW_ANSWER, state)

    text = pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        sql_finished_kb()
    )
    # Парные теги кода восстановлены, а операторы сравнения экранированы.
    assert "<code>SELECT * FROM users WHERE age &gt; 18" in text
    assert "AND id &lt;&gt; 0;" in text
    assert text.count("<code>") == text.count("</code>")
    # Голых `<` / `>` вне тегов не осталось: разметка не сломается.
    assert "id <" not in text and "age >" not in text


async def test_ask_task_escapes_prompt_text(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Условие задачи с `<` и `>` экранируется при показе раунда."""
    tricky_task = SqlTask(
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
        level: ItLevel = ItLevel.MIDDLE,
    ) -> SqlTask:
        return tricky_task

    stub.value(GENERATE, fake_generate)

    pressed = await event_router.callback(router, SqlCb.START, fsm_context())

    text = pressed.message.answers[-1]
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


# ---------------------------------------------------------------------------
# 5. Проверка ответа: вердикт и всегда показанный эталон
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("verdict", "header"),
    [
        pytest.param(SqlVerdict(True, False, "Запрос верный."), "✅ Верно", id="ok"),
        pytest.param(
            SqlVerdict(False, True, "Есть верные мысли."),
            "🟡 Частично верно",
            id="partial",
        ),
        pytest.param(
            SqlVerdict(False, False, "Мимо."),
            "❌ Неверно",
            id="wrong",
        ),
    ],
)
async def test_process_sql_answer_always_shows_reference(
    verdict: SqlVerdict,
    header: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталонный SQL."""
    stub.async_function(CHECK, result=verdict)
    state = fsm_context({sql_handler.ROUND_KEY: ROUND_DATA}, SqlStates.answering)

    message = await event_router.message(sql_router, "SELECT ...", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    # Блок эталона — тот же формат, что у кнопки «📖 Показать эталон».
    assert "📖 <b>Эталон</b>" in text
    assert ROUND_DATA["answer"] in text
    # Эталон уже показан: раунд закрыт, флаг выставлен, разбор в копилку сохранён.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[sql_handler.ANSWER_SHOWN_KEY] is True
    assert data[sql_handler.REVIEW_KEY] == verdict.reply


async def test_process_sql_answer_escapes_reference_html(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Эталон с `<`/`>` в ответе на проверку экранируется, теги кода — нет."""
    stub.async_function(CHECK, result=SqlVerdict(False, False, "a < b — ошибка"))
    state = fsm_context(
        {sql_handler.ROUND_KEY: {**ROUND_DATA, "answer": TRICKY_REFERENCE}},
        SqlStates.answering,
    )

    message = await event_router.message(sql_router, "SELECT ...", state)

    text = message.answers[-1]
    assert "📖 <b>Эталон</b>" in text
    assert "<code>SELECT * FROM users WHERE age &gt; 18" in text
    assert "AND id &lt;&gt; 0;" in text
    assert "a &lt; b — ошибка" in text
    # Голых `<` / `>` вне тегов не осталось: разметка не сломается.
    assert "id <" not in text and "age >" not in text
    assert text.count("<code>") == text.count("</code>")
