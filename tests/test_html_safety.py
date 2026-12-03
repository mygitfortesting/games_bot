"""Регресс: текст LLM с `<` / `>` не ломает HTML во всех играх.

Раньше такие сообщения роняли отправку с ``TelegramBadRequest: can't parse
entities`` — в SQL-условиях и формулировках встречаются ``a < b`` и ``id <> 0``.
Здесь только проверка экранирования рендера: сценарии идут через общие
фикстуры ``event_router`` / ``fsm_state`` и хелперы из ``helpers``.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FsmContextFactory,
    Stubber,
)

from games.common import safe_html_with_code
from games.courage.ai import CourageFeedback
from games.courage.handler import CourageStates, courage_router
from games.echo.ai import EchoRound
from games.echo.handler import echo_router
from games.echo.keyboards import EchoCb
from games.fort.ai import FortRound
from games.fort.handler import FortStates, fort_router
from games.fort.keyboards import FortCb
from games.mozgoboynya.ai import MozgRound
from games.mozgoboynya.handler import _round_text as mozg_round_text
from games.mozgoboynya.handler import mozg_router
from games.mozgoboynya.keyboards import MozgCb
from games.riddle.ai import RiddleRound
from games.riddle.handler import riddle_router
from games.riddle.keyboards import RiddleCb
from games.truth.ai import TruthRound
from games.truth.handler import _round_text as truth_round_text

# Строка, в которой `<` и `>` ломали разметку Telegram.
TRICKY = "если a < b и id <> 0"
ESCAPED = "a &lt; b и id &lt;&gt; 0"


def test_llm_tags_are_escaped_not_rendered() -> None:
    """HTML-теги из текста модели не превращаются в разметку внутри игр."""
    rendered = safe_html_with_code("<b>жирный</b> a < b")

    assert "&lt;b&gt;" in rendered
    assert "a &lt; b" in rendered


# ---------------------------------------------------------------------------
# Экран раунда: генератор подменён, проверяется текст сообщения игроку
# ---------------------------------------------------------------------------

ROUND_GENERATE = "games.fort.handler.generate_fort_riddle"
RIDDLE_GENERATE = "games.riddle.handler.generate_riddle"
MOZG_GENERATE = "games.mozgoboynya.handler.generate_mozg_round"
ECHO_GENERATE = "games.echo.handler.generate_echo_round"


@pytest.mark.parametrize(
    ("router", "generate", "round_data", "signal", "expected"),
    [
        pytest.param(
            fort_router,
            ROUND_GENERATE,
            FortRound(riddle=TRICKY, answer="Ответ"),
            FortCb.START,
            1,
            id="fort-riddle",
        ),
        pytest.param(
            riddle_router,
            RIDDLE_GENERATE,
            RiddleRound(title="Дело", question=TRICKY, answer="Ответ"),
            RiddleCb.START,
            1,
            id="riddle-question",
        ),
        pytest.param(
            mozg_router,
            MOZG_GENERATE,
            MozgRound(category="c", question=TRICKY, answer="o"),
            MozgCb.START,
            1,
            id="mozg-question",
        ),
    ],
)
async def test_round_screen_escapes_llm_text(
    router: Router,
    generate: str,
    round_data: Any,
    signal: str,
    expected: int,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Текст LLM экранируется при показе раунда (счётчик вхождений)."""
    stub.async_function(generate, result=round_data)

    pressed = await event_router.callback(router, signal, fsm_state)

    text = pressed.message.answers[-1]
    assert ESCAPED in text
    assert text.count(ESCAPED) == expected


async def test_echo_round_text_escapes_llm_fields(
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Реплики, варианты и разбор «Эха» экранируются при показе раунда."""
    stub.async_function(
        ECHO_GENERATE,
        result=EchoRound(
            phrases=[TRICKY],
            options=[TRICKY],
            correct_index=0,
            explanation=TRICKY,
        ),
    )

    pressed = await event_router.callback(echo_router, EchoCb.START, fsm_state)

    # Реплика персонажа и вариант ответа уже экранированы в самом раунде.
    assert pressed.message.answers[-1].count(ESCAPED) == 2


async def test_fort_give_up_escapes_answer(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Каноническая разгадка Фура экранируется и на экране сдачи."""
    state = fsm_context(
        {"fort_round": {"riddle": "r", "answer": TRICKY}}, FortStates.solving
    )

    pressed = await event_router.callback(fort_router, FortCb.GIVE_UP, state)

    assert ESCAPED in pressed.message.answers[-1]


async def test_courage_feedback_escapes_llm_fields(
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Разбор и пример супервизора «Тренажёра смелости» экранируются."""
    state = fsm_context(
        {
            "courage_round": {
                "client_phrase": TRICKY,
                "hidden_contradiction": TRICKY,
                "constraint": "c",
                "task": "t",
            }
        },
        CourageStates.waiting_reply,
    )
    stub.async_function(
        "games.courage.handler.evaluate_courage_reply",
        result=CourageFeedback(
            unexpectedness=7,
            contradiction_hit=8,
            contact_dosage=6,
            review=TRICKY,
            example_reply=TRICKY,
        ),
    )

    message = await event_router.message(courage_router, "мой ответ", state)

    assert message.answers[-1].count(ESCAPED) == 3


# ---------------------------------------------------------------------------
# Сборка текста раунда без роутера: только функции рендера
# ---------------------------------------------------------------------------


def test_mozg_round_text_escapes_question() -> None:
    """Текст раунда «Мозгобойни» экранирует категорию и вопрос."""
    text = mozg_round_text(MozgRound(category=TRICKY, question=TRICKY, answer="o"))

    assert text.count(ESCAPED) == 2


def test_truth_round_text_escapes_statement() -> None:
    """Утверждение «Правды или лжи» экранируется в карточке раунда."""
    round_data = TruthRound(
        topic="🎬 Кино", statement=TRICKY, is_true=True, explanation="e"
    )

    text = truth_round_text("🎬 Кино", round_data)

    assert ESCAPED in text
