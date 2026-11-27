"""Регресс: текст LLM с `<` / `>` не ломает HTML во всех играх.

Раньше такие сообщения роняли отправку с ``TelegramBadRequest: can't parse
entities`` — в SQL-условиях и формулировках встречаются ``a < b`` и ``id <> 0``.
"""

from unittest.mock import AsyncMock, MagicMock, patch

from aiogram import types

from games.common import safe_html_with_code
from games.courage.ai import CourageFeedback
from games.courage.handler import check_courage_answer
from games.echo.ai import EchoRound
from games.echo.handler import start_echo
from games.fort.ai import FortRound
from games.fort.handler import give_up_fort, start_fort
from games.mozgoboynya.ai import MozgRound
from games.mozgoboynya.handler import _round_text as mozg_round_text
from games.mozgoboynya.handler import start_mozg
from games.riddle.ai import RiddleRound
from games.riddle.handler import start_riddle
from games.truth.ai import TruthRound
from games.truth.handler import _round_text as truth_round_text

# Строка, в которой `<` и `>` ломали разметку Telegram.
TRICKY = "если a < b и id <> 0"
ESCAPED = "a &lt; b и id &lt;&gt; 0"


def _callback() -> MagicMock:
    """Мок CallbackQuery: сообщение с асинхронным ``answer`` и статусной плашкой."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    status = MagicMock(spec=types.Message)
    status.delete = AsyncMock()
    callback.message.answer = AsyncMock(return_value=status)
    return callback


def _state() -> AsyncMock:
    """Мок FSMContext с пустыми данными и асинхронным ``get_data``."""
    state = AsyncMock()
    state.get_data.return_value = {}
    return state


async def test_fort_round_escapes_riddle() -> None:
    """Загадка Старца Фура с `<` / `>` экранируется при показе раунда."""
    round_data = FortRound(riddle=TRICKY, answer="Ответ")
    callback = _callback()

    with patch(
        "games.fort.handler.generate_fort_riddle",
        new_callable=AsyncMock,
        return_value=round_data,
    ):
        await start_fort(callback, _state())

    text: str = callback.message.answer.await_args.args[0]
    assert ESCAPED in text


async def test_fort_give_up_escapes_answer() -> None:
    """Каноническая разгадка Фура экранируется и на экране сдачи."""
    callback = _callback()
    state = _state()
    state.get_data.return_value = {"fort_round": {"riddle": "r", "answer": TRICKY}}

    await give_up_fort(callback, state)

    text: str = callback.message.answer.await_args.args[0]
    assert ESCAPED in text


async def test_riddle_round_escapes_question() -> None:
    """Вопрос детективной загадки с `<` / `>` экранируется."""
    round_data = RiddleRound(title="Дело", question=TRICKY, answer="Ответ")
    callback = _callback()

    with patch(
        "games.riddle.handler.generate_riddle",
        new_callable=AsyncMock,
        return_value=round_data,
    ):
        await start_riddle(callback, _state())

    text: str = callback.message.answer.await_args.args[0]
    assert ESCAPED in text


def test_mozg_round_text_escapes_question() -> None:
    """Текст раунда «Мозгобойни» экранирует категорию и вопрос."""
    text = mozg_round_text(MozgRound(category=TRICKY, question=TRICKY, answer="o"))

    assert text.count(ESCAPED) == 2


async def test_mozg_round_escapes_question_through_handler() -> None:
    """Старт раунда «Мозгобойни» отправляет экранированный текст."""
    round_data = MozgRound(category="c", question=TRICKY, answer="o")
    callback = _callback()

    with patch(
        "games.mozgoboynya.handler.generate_mozg_round",
        new_callable=AsyncMock,
        return_value=round_data,
    ):
        await start_mozg(callback, _state())

    text: str = callback.message.answer.await_args.args[0]
    assert ESCAPED in text


def test_truth_round_text_escapes_statement() -> None:
    """Утверждение «Правды или лжи» экранируется в карточке раунда."""
    round_data = TruthRound(
        topic="🎬 Кино", statement=TRICKY, is_true=True, explanation="e"
    )

    text = truth_round_text("🎬 Кино", round_data)

    assert ESCAPED in text


def test_llm_tags_are_escaped_not_rendered() -> None:
    """HTML-теги из текста модели не превращаются в разметку внутри игр."""
    rendered = safe_html_with_code("<b>жирный</b> a < b")
    assert "&lt;b&gt;" in rendered
    assert "a &lt; b" in rendered


async def test_echo_round_text_escapes_llm_fields() -> None:
    """Реплики, варианты и разбор «Эха» экранируются при показе раунда."""
    callback = _callback()
    with patch(
        "games.echo.handler.generate_echo_round",
        new_callable=AsyncMock,
        return_value=EchoRound(
            phrases=[TRICKY],
            options=[TRICKY],
            correct_index=0,
            explanation=TRICKY,
        ),
    ):
        await start_echo(callback, _state())

    # Первый answer — статусная плашка, последний — сам раунд.
    text: str = callback.message.answer.await_args.args[0]
    # Реплика персонажа и вариант ответа уже экранированы в самом раунде.
    assert text.count(ESCAPED) == 2


async def test_courage_feedback_escapes_llm_fields() -> None:
    """Разбор и пример супервизора «Тренажёра смелости» экранируются."""
    message = MagicMock(spec=types.Message)
    message.text = "мой ответ"
    status = MagicMock(spec=types.Message)
    status.delete = AsyncMock()
    message.answer = AsyncMock(return_value=status)
    state = _state()
    state.get_data.return_value = {
        "courage_round": {
            "client_phrase": TRICKY,
            "hidden_contradiction": TRICKY,
            "constraint": "c",
            "task": "t",
        }
    }

    with patch(
        "games.courage.handler.evaluate_courage_reply",
        new_callable=AsyncMock,
        return_value=CourageFeedback(
            unexpectedness=7,
            contradiction_hit=8,
            contact_dosage=6,
            review=TRICKY,
            example_reply=TRICKY,
        ),
    ):
        await check_courage_answer(message, state)

    text: str = message.answer.await_args.args[0]
    assert text.count(ESCAPED) == 3
