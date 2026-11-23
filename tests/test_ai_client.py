"""Тесты единого AI-клиента и парсинга LLM-ответов (без реальных запросов)."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from games.courage.ai import (
    CourageFeedback,
    CourageRound,
    evaluate_courage_reply,
    generate_courage_round,
)
from games.echo.ai import EchoRound, generate_echo_round
from services.ai_client import ask_ai_json

pytestmark = pytest.mark.asyncio


class FakeCompletion:
    """Минимальный мок ответа chat.completions.create."""

    def __init__(self, content: str) -> None:
        self.choices = [
            type("C", (), {"message": type("M", (), {"content": content})()})
        ]


def echo_payload() -> dict:
    """Корректный JSON раунда «Эхо»."""
    return {
        "phrases": ["ф1", "ф2", "ф3", "ф4"],
        "options": ["о1", "о2", "о3", "о4"],
        "correct_index": 2,
        "explanation": "разбор",
    }


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_parses_dict(mock_openai_cls) -> None:
    """ask_ai_json возвращает dict из валидного JSON-ответа модели."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        return_value=FakeCompletion(json.dumps({"a": 1}))
    )
    result = await ask_ai_json("system", "user")
    assert result == {"a": 1}


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_strips_extra_text(mock_openai_cls) -> None:
    """JSON, обёрнутый в лишний текст/markdown, успешно вырезается и парсится."""
    client = mock_openai_cls.return_value
    payload = json.dumps(echo_payload(), ensure_ascii=False)
    client.chat.completions.create = AsyncMock(
        return_value=FakeCompletion(f"Вот ответ:\n```json\n{payload}\n```")
    )
    result = await ask_ai_json("system", "user")
    assert result["correct_index"] == 2


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_retries_on_bad_json(mock_openai_cls) -> None:
    """При невалидном JSON функция делает второй запрос и успех на нём."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        side_effect=[
            FakeCompletion("не json вовсе"),
            FakeCompletion(json.dumps({"ok": True})),
        ]
    )
    assert await ask_ai_json("system", "user") == {"ok": True}
    assert client.chat.completions.create.await_count == 2


@patch("games.echo.ai.ask_ai_json", new_callable=AsyncMock)
async def test_generate_echo_round(mock_ask) -> None:
    """generate_echo_round собирает EchoRound из JSON-ответа."""
    mock_ask.return_value = echo_payload()
    round_data = await generate_echo_round()
    assert isinstance(round_data, EchoRound)
    assert round_data.correct_index == 2
    assert len(round_data.options) == 4


@patch("games.courage.ai.ask_ai_json", new_callable=AsyncMock)
async def test_generate_courage_round(mock_ask) -> None:
    """CourageRound собирается из JSON-ответа модели."""
    mock_ask.return_value = {
        "client_phrase": "клиент",
        "hidden_contradiction": "противоречие",
        "constraint": "без вопросов",
        "task": "задание",
    }
    round_data = await generate_courage_round()
    assert isinstance(round_data, CourageRound)
    assert round_data.constraint == "без вопросов"


@patch("games.courage.ai.ask_ai_json", new_callable=AsyncMock)
async def test_evaluate_courage_reply(mock_ask) -> None:
    """Оценка супервизора парсится в CourageFeedback (числа приводятся к int)."""
    mock_ask.return_value = {
        "unexpectedness": "7",
        "contradiction_hit": 8.0,
        "contact_dosage": 6,
        "review": "разбор",
        "example_reply": "пример",
    }
    feedback = await evaluate_courage_reply(
        {
            "client_phrase": "x",
            "hidden_contradiction": "п",
            "constraint": "о",
            "task": "з",
        },
        "ответ",
    )
    assert isinstance(feedback, CourageFeedback)
    assert feedback.unexpectedness == 7
    assert feedback.contradiction_hit == 8
