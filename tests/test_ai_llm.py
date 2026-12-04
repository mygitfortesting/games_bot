"""Специфика «🤖 AI & LLM тренажёра»: сущность ``&amp;`` и промпты.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, уровни сложности, ввод темы в чат, автопоказ эталона, копилка
``SAVE_CARD_TAG`` и HTML-экранирование) проверяются в
``test_it_trainers.py``; здесь только то, чем AI & LLM отличается:
амперсанд в подписи кнопки — HTML-сущность, промпты запрещают Markdown
и HTML в значениях JSON, а формат задачи выбирается взвешенно.
"""

from helpers import FakeAiInstaller, Stubber

from common_keyboards import MainButton
from games.ai_llm import ai as ai_llm_ai
from games.ai_llm import handler as ai_llm_handler
from games.ai_llm.ai import (
    AI_LLM_TASK_TYPES,
    AI_LLM_TOPICS,
    generate_ai_llm_task,
)

# Правила форматирования, которые добавлены в оба системных промпта игры.
FORMAT_RULE = "Не используй Markdown-символы (**, `, #) и HTML-теги (<p>, <br>, <b>)"
FORMAT_CODE_RULE = "для кода используй только тег <code>...</code>"


def test_ai_llm_system_prompts_forbid_markdown() -> None:
    """Оба промпта запрещают Markdown и HTML в JSON, кроме тега ``<code>``."""
    for prompt in (
        ai_llm_ai.SYSTEM_AI_LLM_GEN_PROMPT,
        ai_llm_ai.SYSTEM_AI_LLM_CHECK_PROMPT,
    ):
        assert FORMAT_RULE in prompt
        assert FORMAT_CODE_RULE in prompt


def test_ai_llm_menu_label_uses_html_entity() -> None:
    """Амперсанд в кнопке — сущность ``&amp;``, а статус — обычный текст."""
    assert MainButton.IT_AI_LLM.text == "🤖 AI &amp; LLM тренажёр"
    assert ai_llm_handler.PREPARING_TEXT == "⏳ Готовлю задачу по AI & LLM..."
    # Прогресс и ошибки игры уходят в журнал с именем роутера.
    assert ai_llm_handler.ai_llm_router.name == "ai_llm"


async def test_generate_ai_llm_task_picks_weighted_format(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Формат простого ответа LLM не берётся: модель выбирает его сама."""
    client = fake_ai(
        [
            {
                "topic": AI_LLM_TOPICS[0],
                "task_type": AI_LLM_TASK_TYPES[1],
                "prompt_text": "Что такое эмбеддинг?",
                "answer": "<code>vector</code>",
            }
        ],
        model_name="test/model",
    )
    stub.value("games.ai_llm.ai.pick_seed_word", lambda: "мост")
    stub.value("games.ai_llm.ai.random.choice", lambda items: items[0])
    stub.value(
        "games.ai_llm.ai.random.choices", lambda population, **_: [population[2]]
    )

    task = await generate_ai_llm_task(AI_LLM_TOPICS[0], exclude_tasks=["старая"])

    assert task.task_type == AI_LLM_TASK_TYPES[2]
    assert task.model_name == "test/model"
    assert "старая" in client.calls[0].user_prompt
