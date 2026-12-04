"""Специфика «🌿 Git-тренажёра»: промпты и маркер конфликта.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, уровни сложности, ввод темы в чат, автопоказ эталона, копилка
``SAVE_CARD_TAG`` и HTML-экранирование) проверяются в
``test_it_trainers.py``; здесь только то, чем Git отличается:
промпты по контролю версий и эталон с маркером конфликта ``<<<<<<<``.
"""

from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.git.ai as git_ai
from games.common import ItLevel, build_level_hint
from games.git.ai import (
    GIT_TASK_TYPES,
    GIT_TOPICS,
    GitVerdict,
    generate_git_task,
)
from games.git.handler import GitStates, git_router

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
    """Системные промпты без "Senior" в роли и запрещают HTML-теги в JSON."""
    for prompt in (
        git_ai.SYSTEM_GIT_GEN_PROMPT,
        git_ai.SYSTEM_GIT_CHECK_PROMPT,
    ):
        assert "Senior" not in prompt
        assert "<br>" in prompt

    assert "контролю версий Git" in git_ai.SYSTEM_GIT_GEN_PROMPT


async def test_generate_and_check_git_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    client = fake_ai(
        [
            {
                "topic": GIT_TOPICS[0],
                "task_type": GIT_TASK_TYPES[0],
                "prompt_text": "Покажи состояние репозитория",
                "answer": "<code>git status</code>",
            },
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )

    await generate_git_task(GIT_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await git_ai.check_git_answer(
        task_text="Покажи состояние репозитория",
        reference_answer="git status",
        user_answer="git status",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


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


def test_git_router_keeps_its_name_for_logs() -> None:
    """Роутер Git подписан своим именем: журнал ошибок знает, где упало."""
    assert git_router.name == "git"
