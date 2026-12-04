"""Специфика «🌿 Git-тренажёра»: промпты и маркер конфликта.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, ряд уровней, открытие экрана, ввод темы в чат, уровень в промптах,
автопоказ эталона, копилка ``SAVE_CARD_TAG`` и HTML-экранирование)
проверяются в ``test_it_trainers.py``; здесь только то, чем Git отличается:
промпты по контролю версий и эталон с маркером конфликта ``<<<<<<<``, а
формат из ответа модели приводится к своей подписи.
"""

from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.git.ai as git_ai
from games.common import IT_LEVEL_DIRECTIVE_RULE, ItLevel, build_level_hint
from games.git.ai import (
    GIT_TASK_TYPES,
    GIT_TOPICS,
    GitVerdict,
    generate_git_task,
)
from games.git.handler import GitStates, git_router
from services.ai_client import NO_HTML_IN_JSON_RULE

# Функция проверки ответа, которую подменяют сценарии раунда.
CHECK = "games.git.handler.check_git_answer"

# Данные раунда в том виде, в каком их сохраняет хендлер.
ROUND_DATA: dict[str, str] = {
    "topic": GIT_TOPICS[1],
    "task_type": GIT_TASK_TYPES[1],
    "prompt_text": "Найди ошибку: git push --force origin main",
    "answer": "<code>git push --force-with-lease</code> Ошибка: --force.",
    "model_name": "test/model",
}

# Эталон с маркером конфликта и сравнениями: раньше ломал отправку.
TRICKY_REFERENCE = "<code><<<<<<< HEAD</code> Разбор: маркер HEAD~1 и a < b, id <> 0."
TRICKY_ROUND = {**ROUND_DATA, "answer": TRICKY_REFERENCE}


def test_git_system_prompts_are_level_neutral() -> None:
    """Описание уровней в промптах не дублируется: только ``ItLevel``."""
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (
        git_ai.SYSTEM_GIT_GEN_PROMPT,
        git_ai.SYSTEM_GIT_CHECK_PROMPT,
    ):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)
        assert NO_HTML_IN_JSON_RULE in prompt

    assert "контролю версий Git" in git_ai.SYSTEM_GIT_GEN_PROMPT


async def test_process_git_answer_escapes_conflict_marker(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Маркер конфликта в коде и сравнения рядом экранируются."""
    stub.async_function(CHECK, result=GitVerdict(False, False, "x < y — ошибка"))
    state = fsm_context({"git_round": TRICKY_ROUND}, GitStates.answering)

    message = await event_router.message(git_router, "git log", state)

    text = message.answers[-1]
    assert "<code>&lt;&lt;&lt;&lt;&lt;&lt;&lt; HEAD</code>" in text
    assert "id &lt;&gt; 0" in text
    assert "a &lt; b" in text
    assert text.count("<code>") == text.count("</code>")


async def test_generate_git_task_normalizes_task_type(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Формат задачи от модели приводится к своей подписи из ``GIT_TASK_TYPES``."""
    client = fake_ai(
        [
            {
                "topic": GIT_TOPICS[0],
                "task_type": "🔮 Что произойдёт?",
                "prompt_text": "Что даст git reset --hard",
                "answer": "<code>git reflog</code> до отката",
            }
        ]
    )
    stub.value("games.git.ai.random.choice", lambda items: items[0])

    task = await generate_git_task(GIT_TOPICS[0], level=ItLevel.SENIOR)

    # Формат от модели переопределяется подписью из своего Enum.
    assert task.task_type == GIT_TASK_TYPES[2]
    assert task.topic == GIT_TOPICS[0]
    # В задании только выбранная тема и уровень, без перечня всех тем.
    prompt = client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in prompt
    assert "Остальные темы тренажёра" not in prompt
    assert GIT_TOPICS[1] not in prompt


def test_git_router_keeps_its_name_for_logs() -> None:
    """Роутер Git подписан своим именем: журнал ошибок знает, где упало."""
    assert git_router.name == "git"
