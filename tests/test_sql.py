"""Специфика «🗄 SQL-тренажёра»: сигналы, клавиатуры и история задач.

Общие для всех IT-тренажёров сценарии (уникальность тем и форматов,
ярлыки вердикта, уровни сложности, список тем, автопоказ эталона, копилка
и HTML-экранирование) проверяются в ``test_it_trainers.py``; здесь только то,
чем SQL отличается: темы выбираются кнопками-номерами, меню выбирает уровень
с сигналом ``scope="sql"``, а раунд ведёт историю условий задач.
"""

from aiogram import Router
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    callbacks_of,
)

from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.common import ItLevel, build_level_hint
from games.sql.ai import (
    SQL_TASK_TYPES,
    SQL_TOPICS,
    SqlTask,
    check_sql_answer,
    generate_sql_task,
)
from games.sql.handler import sql_router
from games.sql.keyboards import (
    SqlButton,
    SqlCb,
    SqlTopicCallback,
    sql_menu_kb,
    sql_topics_kb,
)

# Функции модулей, которые подменяются в сценариях раунда SQL.
ASK_TASK = "games.sql.handler._ask_task"
GENERATE = "games.sql.handler.generate_sql_task"

# Эталон и ответ LLM для сценария уровней сложности.
LEVEL_TASK: dict[str, str] = {
    "topic": SQL_TOPICS[0],
    "task_type": SQL_TASK_TYPES[0],
    "prompt_text": "Создай таблицу",
    "answer": "<code>CREATE TABLE t (id int);</code>",
}


def test_sql_menu_kb_adds_level_row() -> None:
    """Меню SQL содержит ряд уровней с сигналами своего экрана (``scope="sql"``)."""
    callbacks = callbacks_of(sql_menu_kb())

    assert {
        ItLevelCallback(level=level, scope="sql").pack() for level in ItLevel
    } <= callbacks
    assert MainButton.BACK_TO_IT.cb in callbacks


def test_sql_topics_kb_numbers_topics_and_adds_navigation() -> None:
    """Клавиатура тем: номера тем, снизу старт раунда и меню игры."""
    markup = sql_topics_kb(len(SQL_TOPICS))

    assert callbacks_of(markup) == {
        *(SqlTopicCallback(index=index).pack() for index in range(len(SQL_TOPICS))),
        SqlCb.START,
        MainCb.IT_SQL,
    }


def test_sql_back_returns_to_game_menu_not_to_round() -> None:
    """Возврат «🔙 В начало» — строковый сигнал меню игры, а не старт раунда."""
    assert SqlButton.BACK.cb == MainCb.IT_SQL
    assert SqlButton.BACK.cb not in {SqlCb.START, SqlCb.NEXT}


async def test_generate_and_check_sql_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает и в генерацию задачи, и в проверку ответа."""
    client = fake_ai(
        [
            dict(LEVEL_TASK),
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


async def test_start_topic_task_rejects_stale_index(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер кнопки вне сохранённого списка не запускает задачу."""
    asked: list[str | None] = []

    async def fake_ask_task(
        *_args: object,
        topic: str | None = None,
    ) -> None:
        """Запоминает тему: в этом сценарии она обязана остаться пустой."""
        asked.append(topic)

    stub.value(ASK_TASK, fake_ask_task)
    state = fsm_context({"sql_topics_list": []})

    pressed = await event_router.callback(
        sql_router, SqlTopicCallback(index=9).pack(), state
    )

    assert asked == []
    assert "Тема не найдена" in pressed.message.answers[-1]


async def test_next_and_start_switch_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«➡️ Ещё по теме» держит закрепление, «🎲 Случайная задача» сбрасывает его."""
    asked: list[str | None] = []

    async def fake_ask_task(
        callback: object,
        state: object,
        topic: str | None = None,
    ) -> None:
        """Запоминает тему, с которой запускали раунд."""
        asked.append(topic)

    stub.value(ASK_TASK, fake_ask_task)
    state = fsm_context({"sql_pinned_topic": SQL_TOPICS[2]})

    await event_router.callback(sql_router, SqlCb.NEXT, state)
    await event_router.callback(sql_router, SqlCb.START, state)

    assert asked == [SQL_TOPICS[2], None]
    assert (await state.get_data())["sql_pinned_topic"] is None


async def test_ask_task_excludes_previous_tasks(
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
        """Запоминает запрет на повторы и отдаёт готовую задачу."""
        captured["excluded"] = list(exclude_tasks or [])
        return SqlTask(
            topic=SQL_TOPICS[0],
            task_type=SQL_TASK_TYPES[0],
            prompt_text="Новая задача про JOIN",
            answer="<code>SELECT 1</code>",
        )

    stub.value(GENERATE, fake_generate)
    state = fsm_context(
        {
            "sql_pinned_topic": SQL_TOPICS[0],
            "sql_task_history": ["Старая задача про DELETE"],
        }
    )

    pressed = await event_router.callback(sql_router, SqlCb.START, state)

    assert captured["excluded"] == ["Старая задача про DELETE"]
    data = await state.get_data()
    assert data["sql_task_history"] == [
        "Старая задача про DELETE",
        "Новая задача про JOIN",
    ]
    assert data["sql_round"]["prompt_text"] == "Новая задача про JOIN"
    # Карточка раунда пришла после плашки «⏳».
    assert "Напиши свой ответ в чат сообщением" in pressed.message.answers[-1]


def test_sql_router_keeps_its_name_for_logs() -> None:
    """Роутер SQL подписан своим именем: журнал ошибок знает, где упало."""
    router: Router = sql_router

    assert router.name == "sql"
    assert MainButton.IT_SQL.cb == MainCb.IT_SQL
