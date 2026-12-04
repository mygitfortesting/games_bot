"""Специфика «🎭 Playwright-тренажёра»: промпты на стек и литерал ``<``.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, уровни сложности, ввод темы в чат, автопоказ эталона, копилка
``SAVE_CARD_TAG`` и HTML-экранирование) проверяются в
``test_it_trainers.py``; здесь только то, чем Playwright отличается:
стек Python + Playwright в промптах и литерал регулярки с ``<`` внутри
блока кода.
"""

from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.playwright.ai as playwright_ai
from common_keyboards import LEVEL_MARK
from games.common import ItLevel, build_level_hint
from games.playwright.ai import (
    PLAYWRIGHT_TASK_TYPES,
    PLAYWRIGHT_TOPICS,
    PlaywrightVerdict,
    generate_playwright_task,
)
from games.playwright.handler import PlaywrightStates, playwright_router

# Функции модулей, которые подменяются в сценариях раунда.
CHECK = "games.playwright.handler.check_playwright_answer"

# Данные раунда в том виде, в каком их сохраняет хендлер.
ROUND_DATA: dict[str, str] = {
    "topic": PLAYWRIGHT_TOPICS[1],
    "task_type": PLAYWRIGHT_TASK_TYPES[1],
    "prompt_text": "Найди баг: sleep вместо expect",
    "answer": "<code>sleep(1)</code> Ошибка: нет автоожидания.",
    "model_name": "test/model",
}

# Подмена генератора при проверке, что директива уровня уезжает в промпт.
LEVEL_TASK: dict[str, str] = {
    "topic": PLAYWRIGHT_TOPICS[0],
    "task_type": PLAYWRIGHT_TASK_TYPES[0],
    "prompt_text": "Напиши тест",
    "answer": "<code>page.goto('/')</code>",
}

# Эталон с символом ``<`` внутри литерала регулярки: ``<y'`` не парный к
# ``<code>``, поэтому оба символа обязаны остаться экранированными.
TRICKY_REFERENCE = (
    "<code>if items_count > 0: expect(url).to_match(r'/x<y')</code> "
    "Разбор: x < 0 не пройдёт проверку."
)
TRICKY_ROUND = {**ROUND_DATA, "answer": TRICKY_REFERENCE}


def test_playwright_generator_keeps_python_stack() -> None:
    """Генератор требует Python + Playwright и запрещает чужие стеки."""
    prompt = playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT

    assert "Не используй JavaScript, TypeScript, Selenium" in prompt
    assert "pytest" in prompt
    assert "Не используй HTML-теги <p>, <br>, <b>" in prompt


def test_playwright_check_rejects_other_stacks() -> None:
    """Проверка оценивает только Python + Playwright, а не Selenium/JS."""
    prompt = playwright_ai.SYSTEM_PLAYWRIGHT_CHECK_PROMPT

    assert "Не оценивай ответ с позиции Selenium" in prompt
    assert "Не предъявляй требования выше уровня" in prompt


async def test_generate_and_check_playwright_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    ok_verdict = {"is_correct": True, "is_partial": False, "reply": "ok"}
    client = fake_ai([dict(LEVEL_TASK), ok_verdict])

    await generate_playwright_task(PLAYWRIGHT_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await playwright_ai.check_playwright_answer(
        task_text="Напиши тест",
        reference_answer="page.goto('/')",
        user_answer="page.goto('/')",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


async def test_process_playwright_answer_escapes_regex_literal(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Одиночный ``<`` внутри кода экранируется: тег ``<code>`` не ломается."""
    stub.async_function(CHECK, result=PlaywrightVerdict(False, False, "x < y — ошибка"))
    state = fsm_context(
        {"playwright_round": TRICKY_ROUND},
        PlaywrightStates.answering,
    )

    message = await event_router.message(playwright_router, "x == 1", state)

    text = message.answers[-1]
    assert "<code>if items_count &gt; 0:" in text
    # Литерал ``'/x<y'`` внутри кода тоже экранирован: одиночный ``<`` не тег.
    assert "/x&lt;y'" in text
    assert "x &lt; 0" in text
    assert text.count("<code>") == text.count("</code>")


def test_playwright_level_mark_is_shared() -> None:
    """Галочка выбранного уровня — общая константа, а не локальная копия."""
    assert LEVEL_MARK == "✅ "
    assert playwright_router.name == "playwright"
