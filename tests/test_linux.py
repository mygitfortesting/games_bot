"""Специфика «🐧 Linux-тренажёра»: промпты и редиректы в командах.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, ряд уровней, открытие экрана, ввод темы в чат, уровень в промптах,
автопоказ эталона, копилка ``SAVE_CARD_TAG`` и HTML-экранирование)
проверяются в ``test_it_trainers.py``; здесь только то, чем Linux отличается:
промпты под DevOps-инженера и эталон с перенаправлением ``2>&1``.
"""

from helpers import EventRouter, FsmContextFactory, Stubber

import games.linux.ai as linux_ai
from games.common import IT_LEVEL_DIRECTIVE_RULE
from games.linux.ai import (
    LINUX_TASK_TYPES,
    LINUX_TOPICS,
    LinuxVerdict,
)
from games.linux.handler import LinuxStates, linux_router
from services.ai_client import NO_HTML_IN_JSON_RULE

# Функция проверки ответа, которую подменяют сценарии раунда.
CHECK = "games.linux.handler.check_linux_answer"

# Данные раунда в том виде, в каком их сохраняет хендлер.
ROUND_DATA: dict[str, str] = {
    "topic": LINUX_TOPICS[1],
    "task_type": LINUX_TASK_TYPES[1],
    "prompt_text": "Найди ошибку: sleep вместо ожидания в цикле",
    "answer": "<code>tail -n 50 app.log</code> Ошибка: неверный флаг.",
    "model_name": "test/model",
}

# Эталон с перенаправлениями и сравнением: символы ломали HTML-разметку.
TRICKY_REFERENCE = (
    "<code>cat logs | grep err 2>&1</code> Разбор: id <> 0 не пройдёт, a < b."
)
TRICKY_ROUND = {**ROUND_DATA, "answer": TRICKY_REFERENCE}


def test_linux_system_prompts_target_devops() -> None:
    """Промпты пишет DevOps-инженер: планку задаёт только ``ItLevel``."""
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (
        linux_ai.SYSTEM_LINUX_GEN_PROMPT,
        linux_ai.SYSTEM_LINUX_CHECK_PROMPT,
    ):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)
        assert NO_HTML_IN_JSON_RULE in prompt

    assert "DevOps-инженер" in linux_ai.SYSTEM_LINUX_GEN_PROMPT


async def test_process_linux_answer_escapes_redirects(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Редиректы ``2>&1`` и сравнения экранируются, теги кода — нет."""
    stub.async_function(CHECK, result=LinuxVerdict(False, False, "x < y — ошибка"))
    state = fsm_context({"linux_round": TRICKY_ROUND}, LinuxStates.answering)

    message = await event_router.message(linux_router, "grep", state)

    text = message.answers[-1]
    assert "<code>cat logs | grep err 2&gt;&amp;1</code>" in text
    assert "id &lt;&gt; 0" in text
    assert "a &lt; b" in text
    assert text.count("<code>") == text.count("</code>")


def test_linux_router_keeps_its_name_for_logs() -> None:
    """Роутер Linux подписан своим именем: журнал ошибок знает, где упало."""
    assert linux_router.name == "linux"
