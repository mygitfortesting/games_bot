"""Специфика «🐧 Linux-тренажёра»: промпты и редиректы в командах.

Общие сценарии всех IT-тренажёров (уникальность тем и форматов, ярлыки
вердикта, уровни сложности, ввод темы в чат, автопоказ эталона, копилка
``SAVE_CARD_TAG`` и HTML-экранирование) проверяются в
``test_it_trainers.py``; здесь только то, чем Linux отличается:
промпты под DevOps-инженера и эталон с перенаправлением ``2>&1``.
"""

from helpers import EventRouter, FakeAiInstaller, FsmContextFactory, Stubber

import games.linux.ai as linux_ai
from games.common import ItLevel, build_level_hint
from games.linux.ai import (
    LINUX_TASK_TYPES,
    LINUX_TOPICS,
    LinuxVerdict,
    generate_linux_task,
)
from games.linux.handler import LinuxStates, linux_router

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


def test_linux_system_prompts_are_level_neutral() -> None:
    """Системные промпты без "Senior" в роли и запрещают HTML-теги в JSON."""
    for prompt in (
        linux_ai.SYSTEM_LINUX_GEN_PROMPT,
        linux_ai.SYSTEM_LINUX_CHECK_PROMPT,
    ):
        assert "Senior" not in prompt
        assert "<br>" in prompt

    assert "DevOps-инженер" in linux_ai.SYSTEM_LINUX_GEN_PROMPT


async def test_generate_and_check_linux_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    client = fake_ai(
        [
            {
                "topic": LINUX_TOPICS[0],
                "task_type": LINUX_TASK_TYPES[0],
                "prompt_text": "Перейди в /tmp",
                "answer": "<code>cd /tmp</code>",
            },
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )

    await generate_linux_task(LINUX_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await linux_ai.check_linux_answer(
        task_text="Перейди в /tmp",
        reference_answer="cd /tmp",
        user_answer="cd /tmp",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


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
