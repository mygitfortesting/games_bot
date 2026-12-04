"""Специфика «🎭 Playwright-тренажёра»: промпты на стек и литерал ``<``.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, ряд уровней, открытие экрана, ввод темы в чат, уровень в промптах,
автопоказ эталона, копилка ``SAVE_CARD_TAG`` и HTML-экранирование)
проверяются в ``test_it_trainers.py``; здесь только то, чем Playwright
отличается: стек Python + Playwright в промптах, взвешенный выбор формата
задач и литерал регулярки с ``<`` внутри блока кода.
"""

from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.playwright.ai as playwright_ai
from games.common import IT_LEVEL_DIRECTIVE_RULE, ItLevel, build_level_hint
from games.playwright.ai import (
    PLAYWRIGHT_TASK_TYPES,
    PLAYWRIGHT_TOPICS,
    PlaywrightVerdict,
    generate_playwright_task,
)
from games.playwright.handler import PlaywrightStates, playwright_router
from services.ai_client import NO_HTML_IN_JSON_RULE

# Функция проверки ответа, которую подменяют сценарии раунда.
CHECK = "games.playwright.handler.check_playwright_answer"

# Данные раунда в том виде, в каком их сохраняет хендлер.
ROUND_DATA: dict[str, str] = {
    "topic": PLAYWRIGHT_TOPICS[1],
    "task_type": PLAYWRIGHT_TASK_TYPES[1],
    "prompt_text": "Найди баг: sleep вместо expect",
    "answer": "<code>sleep(1)</code> Ошибка: нет автоожидания.",
    "model_name": "test/model",
}

# Эталон с символом ``<`` внутри литерала регулярки: ``<y'`` не парный к
# ``<code>``, поэтому оба символа обязаны остаться экранированными.
TRICKY_REFERENCE = (
    "<code>if items_count > 0: expect(url).to_match(r'/x<y')</code> "
    "Разбор: x < 0 не пройдёт проверку."
)
TRICKY_ROUND = {**ROUND_DATA, "answer": TRICKY_REFERENCE}

# Подмены случайных выборов: формат задаёт ``random.choices`` генератора.
PICK_CHOICE = "games.playwright.ai.random.choice"
PICK_WEIGHTED_CHOICE = "games.playwright.ai.random.choices"


def test_playwright_generator_keeps_python_stack() -> None:
    """Генератор требует Python + Playwright и запрещает чужие стеки."""
    prompt = playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT

    assert "Язык: только Python" in prompt
    assert "Не используй JavaScript, TypeScript, Selenium" in prompt
    assert "Не смешивай синхронный и асинхронный API" in prompt
    # Код в условии и эталоне — в <code>, остальные теги запрещены.
    assert "оборачивай в тег <code>...</code>" in prompt
    assert NO_HTML_IN_JSON_RULE in prompt


def test_playwright_check_rejects_other_stacks() -> None:
    """Проверка оценивает только Python + Playwright, а не Selenium/JS."""
    prompt = playwright_ai.SYSTEM_PLAYWRIGHT_CHECK_PROMPT

    assert "Не оценивай ответ с позиции Selenium" in prompt
    assert NO_HTML_IN_JSON_RULE in prompt


def test_playwright_system_prompts_are_level_neutral() -> None:
    """Описание уровней в промптах не дублируется: только ``ItLevel``."""
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (
        playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT,
        playwright_ai.SYSTEM_PLAYWRIGHT_CHECK_PROMPT,
    ):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)


async def test_playwright_prompt_has_level_and_no_topic_list(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """В задании только выбранная тема и уровень, без перечня всех тем."""
    client = fake_ai(
        [
            {
                "topic": PLAYWRIGHT_TOPICS[0],
                "task_type": PLAYWRIGHT_TASK_TYPES[0],
                "prompt_text": "Напиши тест",
                "answer": "<code>expect(page).to_have_title()</code>",
            }
        ]
    )
    stub.value(PICK_CHOICE, lambda items: items[0])
    stub.value(PICK_WEIGHTED_CHOICE, lambda population, **_: [population[0]])

    await generate_playwright_task(PLAYWRIGHT_TOPICS[0], level=ItLevel.JUNIOR)

    prompt = client.calls[0].user_prompt
    assert build_level_hint(ItLevel.JUNIOR) in prompt
    assert "Остальные темы тренажёра" not in prompt
    assert PLAYWRIGHT_TOPICS[1] not in prompt


async def test_playwright_retries_on_broken_json(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Битый JSON первой попытки не валит игру: второй ответ её спасает."""
    good = {
        "topic": PLAYWRIGHT_TOPICS[0],
        "task_type": PLAYWRIGHT_TASK_TYPES[0],
        "prompt_text": "Напиши тест",
        "answer": "<code>expect(page).to_have_title()</code>",
    }
    client = fake_ai([{}, good])
    stub.value(PICK_CHOICE, lambda items: items[0])
    stub.value(PICK_WEIGHTED_CHOICE, lambda population, **_: [population[0]])

    task = await generate_playwright_task(PLAYWRIGHT_TOPICS[0])

    assert len(client.calls) == 2
    assert task.prompt_text == good["prompt_text"]
    assert task.answer == good["answer"]


async def test_playwright_format_is_weighted_for_code_tasks(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Формат берётся взвешенным выбором генератора, а не из ответа модели."""
    client = fake_ai(
        [
            {
                "topic": PLAYWRIGHT_TOPICS[0],
                "task_type": PLAYWRIGHT_TASK_TYPES[1],
                "prompt_text": "Напиши тест",
                "answer": "<code>expect(page).to_have_title()</code>",
            }
        ]
    )
    stub.value(PICK_CHOICE, lambda items: items[0])
    stub.value(PICK_WEIGHTED_CHOICE, lambda population, **_: [population[2]])

    task = await generate_playwright_task(PLAYWRIGHT_TOPICS[0])

    assert task.task_type == PLAYWRIGHT_TASK_TYPES[2]
    assert PLAYWRIGHT_TASK_TYPES[2] in client.calls[0].user_prompt


async def test_process_playwright_answer_escapes_regex_literal(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Одиночный ``<`` внутри кода экранируется: тег ``<code>`` не ломается."""
    verdict = PlaywrightVerdict(False, False, "x < y — ошибка")
    stub.async_function(CHECK, result=verdict)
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


def test_playwright_router_keeps_its_name_for_logs() -> None:
    """Роутер Playwright подписан своим именем: журнал ошибок знает, где упало."""
    assert playwright_router.name == "playwright"
