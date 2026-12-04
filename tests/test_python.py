"""Специфика «🐍 Python-тренажёра» и парсеры его моделей.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, ряд уровней, ввод темы в чат, уровень в промптах, автопоказ
эталона, копилка ``SAVE_CARD_TAG`` и HTML-экранирование) проверяются в
``test_it_trainers.py``; здесь только то, чем Python отличается:
генератор требует дословной темы от модели, а его промпты нейтральны к
уровню и проверяются явно.
"""

import pytest
from helpers import FakeAiInstaller, Stubber

import games.python.ai as python_ai
from games.common import ItLevel, build_level_hint
from games.python.ai import (
    PYTHON_TASK_TYPES,
    PYTHON_TOPICS,
    PythonTask,
    check_python_answer,
    generate_python_task,
)
from games.python.handler import PythonStates, python_router

# Ответ LLM, который возвращает генератор в сценариях.
LLM_TASK: dict[str, str] = {
    "topic": PYTHON_TOPICS[0],
    "task_type": PYTHON_TASK_TYPES[0],
    "prompt_text": "Напиши функцию",
    "answer": "<code>def f(): ...</code>",
}


async def test_generate_python_task_retries_on_other_topic(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Модель, вернувшая другую тему, считается ошибкой: второй ответ решает."""
    other_topic = {**LLM_TASK, "topic": PYTHON_TOPICS[1]}
    good_topic = {**LLM_TASK, "topic": PYTHON_TOPICS[0]}
    client = fake_ai([other_topic, good_topic])
    stub.value("games.python.ai.random.choice", lambda items: items[0])

    task = await generate_python_task(PYTHON_TOPICS[0])

    assert len(client.calls) == 2
    assert task.topic == PYTHON_TOPICS[0]


def test_python_system_prompts_are_level_neutral() -> None:
    """Системные промпты без "Senior" в роли и запрещают HTML-теги в JSON."""
    for prompt in (
        python_ai.SYSTEM_PYTHON_GEN_PROMPT,
        python_ai.SYSTEM_PYTHON_CHECK_PROMPT,
    ):
        assert "Senior" not in prompt
        assert "<br>" in prompt

    assert "опытный Python-разработчик, QA-инженер" in (
        python_ai.SYSTEM_PYTHON_GEN_PROMPT
    )


async def test_generate_and_check_python_use_level(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    fallback = {"is_correct": True, "is_partial": False, "reply": "ok"}
    client = fake_ai([dict(LLM_TASK), fallback])
    stub.value("games.python.ai.random.choice", lambda items: items[0])

    await generate_python_task(PYTHON_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await check_python_answer(
        task_text="Напиши функцию",
        reference_answer="def f(): ...",
        user_answer="def f(): ...",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


async def test_generate_python_task_raises_on_broken_json(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Если оба ответа модели без нужных полей, генератор падает, а не врёт."""
    fake_ai([{}, {}])
    stub.value("games.python.ai.random.choice", lambda items: items[0])

    with pytest.raises(KeyError):
        await generate_python_task(PYTHON_TOPICS[0])


def test_python_task_model_keeps_fields() -> None:
    """Модель задачи хранит тему, формат, условие, эталон и имя модели."""
    task = PythonTask(
        topic=PYTHON_TOPICS[0],
        task_type=PYTHON_TASK_TYPES[2],
        prompt_text="Что выведет print(1)",
        answer="<code>1</code>",
        model_name="primary/model",
    )

    assert task.model_name == "primary/model"
    assert task.task_type == PYTHON_TASK_TYPES[2]


async def test_check_python_answer_parses_json(fake_ai: FakeAiInstaller) -> None:
    """Проверка ответа разбирает флаги и разбор из JSON модели."""
    fake_ai([{"is_correct": "да", "is_partial": True, "reply": "почти"}])

    verdict = await check_python_answer(
        task_text="Напиши функцию",
        reference_answer="def f(): ...",
        user_answer="pass",
    )

    # Строковое «да» читается как ``True``, а частичность снимается.
    assert verdict.is_correct is True
    assert verdict.is_partial is False
    assert verdict.reply == "почти"


def test_python_states_wait_for_chat_number() -> None:
    """У Python две стадии: ответ на задачу и ввод номера темы в чат."""
    assert PythonStates.answering.state.endswith("answering")
    assert PythonStates.choosing_topic.state.endswith("choosing_topic")
    assert python_router.name == "python"
