"""Специфика «🗄 SQL-тренажёра»: закреплённая тема и история задач.

Общие для всех IT-тренажёров сценарии (уникальность тем и форматов,
ярлыки вердикта, ряд уровней, открытие экрана, список тем и кнопки-номера,
уровень в промптах, автопоказ эталона, копилка и HTML-экранирование)
проверяются в ``test_it_trainers.py``; здесь только то, чем SQL отличается:
устаревший номер темы, закрепление темы, история условий задач и разбор
формата из ответа модели.
"""

from aiogram import Router
from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.sql.ai as sql_ai
from common_keyboards import MainCb
from games.common import IT_LEVEL_DIRECTIVE_RULE, ItLevel, build_level_hint
from games.sql.ai import (
    SQL_TASK_TYPES,
    SQL_TOPICS,
    SqlTask,
    generate_sql_task,
)
from games.sql.handler import sql_router
from games.sql.keyboards import SqlButton, SqlCb, SqlTopicCallback

# Функции модулей, которые подменяются в сценариях раунда SQL.
ASK_TASK = "games.sql.handler._ask_task"
GENERATE = "games.sql.handler.generate_sql_task"

# Ответ LLM для сценария выбора темы и разбора формата.
LEVEL_TASK: dict[str, str] = {
    "topic": SQL_TOPICS[0],
    "task_type": SQL_TASK_TYPES[0],
    "prompt_text": "Создай таблицу",
    "answer": "<code>CREATE TABLE t (id int);</code>",
}


def test_sql_back_returns_to_game_menu_not_to_round() -> None:
    """Возврат в меню игры — сигнал ``MainCb.IT_SQL``, а не старт раунда."""
    assert SqlButton.BACK.cb == MainCb.IT_SQL
    assert SqlButton.BACK.cb not in {SqlCb.START, SqlCb.NEXT}


def test_sql_normalizes_task_type_from_model() -> None:
    """Формат задачи от модели приводится к подписи из ``SQL_TASK_TYPES``."""
    assert sql_ai._normalize_task_type("🐞 найди баг") == SQL_TASK_TYPES[1]
    assert sql_ai._normalize_task_type("🔮 что вернёт") == SQL_TASK_TYPES[2]
    assert sql_ai._normalize_task_type("✍️ напиши") == SQL_TASK_TYPES[0]


async def test_sql_generator_passes_chosen_topic(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Название темы уходит в задание, а выбранная тема — в ``SqlTask``."""
    client = fake_ai([dict(LEVEL_TASK)])
    stub.value("games.sql.ai.random.choice", lambda items: items[0])

    task = await generate_sql_task(SQL_TOPICS[2])

    # Задание модели подписано выбранной темой (а не случайной).
    assert f"по теме «{SQL_TOPICS[2]}»" in client.calls[0].user_prompt
    # Тема в результате фиксируется кодом, а не значением из JSON модели.
    assert task.topic == SQL_TOPICS[2]
    assert task.task_type == SQL_TASK_TYPES[0]
    assert task.answer == LEVEL_TASK["answer"]


async def test_sql_prompt_has_level_and_no_topic_list(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """В задании только выбранная тема и уровень, без перечня всех тем."""
    client = fake_ai([dict(LEVEL_TASK)])
    stub.value("games.sql.ai.random.choice", lambda items: items[0])

    await generate_sql_task(SQL_TOPICS[2], level=ItLevel.JUNIOR)

    prompt = client.calls[0].user_prompt
    assert build_level_hint(ItLevel.JUNIOR) in prompt
    assert "Остальные темы тренажёра" not in prompt
    assert SQL_TOPICS[0] not in prompt
    assert IT_LEVEL_DIRECTIVE_RULE in sql_ai.SYSTEM_SQL_GEN_PROMPT
    assert "Junior" not in sql_ai.SYSTEM_SQL_CHECK_PROMPT
    assert IT_LEVEL_DIRECTIVE_RULE in sql_ai.SYSTEM_SQL_CHECK_PROMPT


async def test_generate_sql_task_keeps_coded_task_type(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Формат задачи фиксирует генератор, а не JSON модели."""
    client = fake_ai(
        [
            {
                "topic": SQL_TOPICS[0],
                "task_type": "🐞 найди баг в запросе",
                "prompt_text": "Найди баг в LEFT JOIN",
                "answer": "<code>WHERE</code> перенесён в ON",
            }
        ]
    )
    # Оба случайных выбора дают нулевой элемент: тема и формат — первые.
    stub.value("games.sql.ai.random.choice", lambda items: items[0])

    task = await generate_sql_task(SQL_TOPICS[0])

    # «🐞» из JSON не перебивает формат, выбранный кодом (``✍️ Напиши запрос``).
    assert task.task_type == SQL_TASK_TYPES[0]
    assert SQL_TASK_TYPES[0] in client.calls[0].user_prompt
    assert client.calls[0].temperature == 0.9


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
