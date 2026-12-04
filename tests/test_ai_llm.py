"""Специфика «🤖 AI & LLM тренажёра»: сущность ``&amp;`` и промпты.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, ряд уровней, открытие экрана, ввод темы в чат, уровень в промптах,
автопоказ эталона, копилка ``SAVE_CARD_TAG`` и HTML-экранирование)
проверяются в ``test_it_trainers.py``; здесь только то, чем AI & LLM
отличается: амперсанд в кнопке, в меню и в текстах — HTML-сущность
``&amp;``, а системные промпты запрещают HTML и Markdown в значениях JSON.
"""

from helpers import EventRouter, FsmContextFactory, Stubber

import games.ai_llm.ai as ai_llm_ai
import games.ai_llm.handler as ai_llm_handler
from common_keyboards import MainButton
from games.ai_llm.ai import AI_LLM_TASK_TYPES, AI_LLM_TOPICS, AiLlmTask
from games.ai_llm.keyboards import AiLlmCb
from games.common import IT_LEVEL_DIRECTIVE_RULE, ItLevel
from services.ai_client import NO_HTML_IN_JSON_RULE


def test_ai_llm_system_prompts_forbid_markdown() -> None:
    """Оба промпта запрещают HTML-теги и Markdown в значениях JSON."""
    for prompt in (
        ai_llm_ai.SYSTEM_AI_LLM_GEN_PROMPT,
        ai_llm_ai.SYSTEM_AI_LLM_CHECK_PROMPT,
    ):
        assert NO_HTML_IN_JSON_RULE in prompt


def test_ai_llm_system_prompts_are_level_neutral() -> None:
    """Описание уровней в промптах не дублируется: только ``ItLevel``."""
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (
        ai_llm_ai.SYSTEM_AI_LLM_GEN_PROMPT,
        ai_llm_ai.SYSTEM_AI_LLM_CHECK_PROMPT,
    ):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)


def test_ai_llm_menu_label_uses_html_entity() -> None:
    """Амперсанд в кнопке и в меню — сущность ``&amp;``, иначе HTML ломается."""
    assert MainButton.IT_AI_LLM.text == "🤖 AI &amp; LLM тренажёр"

    menu_text = ai_llm_handler._menu_text(ItLevel.MIDDLE)

    assert "🤖 <b>AI &amp; LLM тренажёр</b>" in menu_text
    assert "🎯 <b>Уровень сложности:</b> 🟡 Middle" in menu_text


async def test_ai_llm_round_card_escapes_ampersand(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
    stub: Stubber,
) -> None:
    """В карточке раунда амперсанд и условия ``<`` экранируются, теги — нет."""
    tricky = AiLlmTask(
        topic=AI_LLM_TOPICS[0],
        task_type=AI_LLM_TASK_TYPES[0],
        prompt_text="Ставка & вывод: a < b?",
        answer="<code>a < b</code>",
    )
    stub.async_function("games.ai_llm.handler.generate_ai_llm_task", result=tricky)

    pressed = await event_router.callback(
        ai_llm_handler.ai_llm_router,
        AiLlmCb.START,
        fsm_context(),
    )

    text = pressed.message.answers[-1]
    assert "Ставка &amp; вывод: a &lt; b?" in text
    assert "<b>Тема:</b> «" in text


def test_ai_llm_router_keeps_its_name_for_logs() -> None:
    """Роутер AI & LLM подписан своим именем: журнал ошибок знает, где упало."""
    assert ai_llm_handler.ai_llm_router.name == "ai_llm"
