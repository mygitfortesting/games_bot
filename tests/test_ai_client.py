"""Тесты единого AI-клиента и парсинга LLM-ответов (без реальных запросов)."""

import json
import os
import sys
from unittest.mock import AsyncMock, patch

import openai
import pytest

from games.courage.ai import (
    CourageFeedback,
    CourageRound,
    evaluate_courage_reply,
    generate_courage_round,
)
from games.echo.ai import EchoRound, generate_echo_round
from services.ai_client import (
    AI_TIMEOUT_SECONDS,
    DEFAULT_BACKUP2_BASE_URL,
    DEFAULT_BACKUP2_MODEL,
    DEFAULT_FALLBACK_MODELS,
    _model_chain,
    ask_ai_json,
    build_exclusion_hint,
    format_attempts_label,
    format_model_footer,
    parse_bool,
    user_pick_prompt,
)

# asyncio_mode = "auto" в pyproject.toml сам запускает async-тесты:
# модульный mark не нужен и только предупреждает на синхронных тестах.


class FakeCompletion:
    """Минимальный мок ответа chat.completions.create."""

    def __init__(self, content: str) -> None:
        self.choices = [
            type("C", (), {"message": type("M", (), {"content": content})()})
        ]


@pytest.fixture(autouse=True)
def _clean_ai_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Гарантирует одинаковое окружение в CI и локально (независимо от .env)."""
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)
    monkeypatch.delenv("AI_FALLBACK_MODELS", raising=False)
    monkeypatch.delenv("BACKUP_AI_API_KEY", raising=False)
    monkeypatch.delenv("BACKUP2_AI_API_KEY", raising=False)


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
    model_name = result.pop("_model")
    assert result == {"a": 1}
    assert model_name == "primary/primary-model"


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_reports_successful_model(mock_openai_cls) -> None:
    """Служебное поле ``_model`` = «провайдер/модель», ответившая первой."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        side_effect=[
            make_status_error(503),
            FakeCompletion(json.dumps({"ok": True})),
        ]
    )
    result = await ask_ai_json("system", "user")
    assert result["_model"] == "primary/gemini-3.5-flash-lite"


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
    result = await ask_ai_json("system", "user")
    assert result["ok"] is True
    assert client.chat.completions.create.await_count == 2


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_uses_no_sdk_retries_and_short_timeout(
    mock_openai_cls,
) -> None:
    """SDK не должен сам ретраить и ждать долго: переключаемся на другую модель."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        return_value=FakeCompletion(json.dumps({"ok": True}))
    )
    await ask_ai_json("system", "user")
    kwargs = mock_openai_cls.call_args.kwargs
    assert kwargs["max_retries"] == 0
    assert kwargs["timeout"] == AI_TIMEOUT_SECONDS == 15.0


def make_status_error(status: int) -> openai.APIStatusError:
    """Создаёт ошибку SDK с нужным HTTP-статусом (503 / 429 / 404)."""
    error_cls = {
        400: openai.BadRequestError,
        404: openai.NotFoundError,
        429: openai.RateLimitError,
        503: openai.InternalServerError,
    }[status]
    http = sys.modules[openai.APIStatusError.__init__.__globals__["httpx2"].__name__]
    request = http.Request("POST", "https://openrouter.ai/api/v1/chat")
    response = http.Response(status, request=request)
    return error_cls("model unavailable", response=response, body=None)


@pytest.fixture(autouse=True)
def _default_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Задаёт основную модель и стандартную цепочку запасных для тестов."""
    monkeypatch.setenv("AI_MODEL", "primary-model")
    monkeypatch.delenv("AI_FALLBACK_MODELS", raising=False)


@pytest.fixture(autouse=True)
def _isolated_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Изолирует тесты от ключей/URL резервных провайдеров из окружения."""
    for name in (
        "BACKUP_AI_API_KEY",
        "BACKUP_AI_BASE_URL",
        "BACKUP_AI_MODEL",
        "BACKUP2_AI_API_KEY",
        "BACKUP2_AI_BASE_URL",
        "BACKUP2_AI_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_falls_back_on_overload(mock_openai_cls) -> None:
    """При 503 на основной модели запрос уходит на первую запасную."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        side_effect=[
            make_status_error(503),
            FakeCompletion(json.dumps({"ok": True})),
        ]
    )
    result = await ask_ai_json("system", "user")
    assert result["ok"] is True
    calls = client.chat.completions.create.await_args_list
    assert [call.kwargs["model"] for call in calls] == [
        "primary-model",
        "gemini-3.5-flash-lite",
    ]


@pytest.mark.parametrize("status", [429, 404, 400])
@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_falls_back_on_other_statuses(
    mock_openai_cls, status: int
) -> None:
    """429, 404 и 400 (нет json_object/system) сразу переключают модель."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        side_effect=[
            make_status_error(status),
            FakeCompletion(json.dumps({"ok": True})),
        ]
    )
    result = await ask_ai_json("system", "user")
    assert result["ok"] is True
    assert client.chat.completions.create.await_count == 2


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_reraises_when_all_models_busy(mock_openai_cls) -> None:
    """Если упали все модели цепочки, ошибка уходит наверх (её ловит bot.py)."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(side_effect=make_status_error(503))
    with pytest.raises(openai.InternalServerError):
        await ask_ai_json("system", "user")
    # Все модели основной цепочки + резервные провайдеры (если их ключи заданы).
    expected_calls = len(_model_chain()) + (
        1 if os.getenv("BACKUP_AI_API_KEY", "").strip() else 0
    )
    expected_calls += 1 if os.getenv("BACKUP2_AI_API_KEY", "").strip() else 0
    assert client.chat.completions.create.await_count == expected_calls


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_falls_back_to_second_backup(
    mock_openai_cls, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Если основная цепочка и OpenRouter упали, запрос уходит в Cohere."""
    monkeypatch.setenv("BACKUP_AI_API_KEY", "backup-1")
    monkeypatch.setenv("BACKUP2_AI_API_KEY", "backup-2")
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        side_effect=[
            *(make_status_error(503) for _ in _model_chain()),
            make_status_error(503),  # первый резерв (OpenRouter)
            FakeCompletion(json.dumps({"ok": True})),  # второй резерв (Cohere)
        ]
    )
    result = await ask_ai_json("system", "user")
    assert result["ok"] is True
    assert client.chat.completions.create.await_count == len(_model_chain()) + 2
    last_kwargs = mock_openai_cls.call_args.kwargs
    assert last_kwargs["api_key"] == "backup-2"
    assert last_kwargs["base_url"] == DEFAULT_BACKUP2_BASE_URL
    assert last_kwargs["base_url"] == "https://api.cohere.com/compatibility/v1"
    assert (
        client.chat.completions.create.await_args.kwargs["model"]
        == DEFAULT_BACKUP2_MODEL.split(",")[0]
    )
    assert client.chat.completions.create.await_args.kwargs[
        "model"
    ] in DEFAULT_BACKUP2_MODEL.split(",")


@patch("services.ai_client.AsyncOpenAI")
async def test_ask_ai_json_passes_temperature(mock_openai_cls) -> None:
    """temperature пробрасывается в запрос, по умолчанию — 0.8."""
    client = mock_openai_cls.return_value
    client.chat.completions.create = AsyncMock(
        return_value=FakeCompletion(json.dumps({"ok": True}))
    )
    await ask_ai_json("system", "user")
    assert client.chat.completions.create.await_args.kwargs["temperature"] == 0.8

    await ask_ai_json("system", "user", temperature=0.2)
    assert client.chat.completions.create.await_args.kwargs["temperature"] == 0.2


def test_default_fallback_models_order() -> None:
    """Самые быстрые модели с квотой 500/день идут первыми."""
    assert DEFAULT_FALLBACK_MODELS.split(",")[:2] == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]


def test_parse_bool_accepts_model_variants() -> None:
    """Общий parse_bool понимает bool, строки и русские «да/нет»."""
    assert parse_bool(True) is True
    assert parse_bool("True") is True
    assert parse_bool("1") is True
    assert parse_bool("да") is True
    assert parse_bool("false") is False
    assert parse_bool("0") is False


def test_exclusion_hint_is_empty_without_history() -> None:
    """Без истории в промпт не добавляется пустой запрет."""
    assert build_exclusion_hint([]) == ""
    assert "СТРОГИЙ ЗАПРЕТ" in build_exclusion_hint(["a", "b"])
    assert "a, b" in build_exclusion_hint(["a", "b"], separator=", ")


def test_prompt_helpers_format_text() -> None:
    """Разделители истории и подписи раундов совпадают с форматом игр."""
    assert "«мост»" in user_pick_prompt("Сгенерируй вопрос.", "мост")
    assert format_attempts_label(3) == "Попыток: 3"
    assert format_model_footer("") == ""


@patch("games.echo.ai.ask_ai_json", new_callable=AsyncMock)
async def test_generate_echo_round(mock_ask) -> None:
    """generate_echo_round собирает EchoRound из JSON-ответа."""
    mock_ask.return_value = echo_payload()
    round_data = await generate_echo_round()
    assert isinstance(round_data, EchoRound)
    assert round_data.correct_index == 2
    assert len(round_data.options) == 4


@patch("games.echo.ai.ask_ai_json", new_callable=AsyncMock)
async def test_generate_echo_round_keeps_model_name(mock_ask) -> None:
    """Служебное поле ``_model`` сохраняется в ``EchoRound.model_name``."""
    mock_ask.return_value = {**echo_payload(), "_model": "primary/gemini-3.5-flash"}
    round_data = await generate_echo_round()
    assert round_data.model_name == "primary/gemini-3.5-flash"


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
    assert round_data.model_name == ""


@patch("games.courage.ai.ask_ai_json", new_callable=AsyncMock)
async def test_courage_keeps_model_name(mock_ask) -> None:
    """``_model`` попадает и в кейс, и в оценку супервизора."""
    mock_ask.return_value = {
        "client_phrase": "к",
        "hidden_contradiction": "п",
        "constraint": "о",
        "task": "з",
        "unexpectedness": 7,
        "contradiction_hit": 8,
        "contact_dosage": 6,
        "review": "разбор",
        "example_reply": "пример",
        "_model": "backup2/command-a-03-2025",
    }
    round_data = await generate_courage_round()
    feedback = await evaluate_courage_reply(
        {
            "client_phrase": "к",
            "hidden_contradiction": "п",
            "constraint": "о",
            "task": "з",
        },
        "ответ",
    )
    assert round_data.model_name == "backup2/command-a-03-2025"
    assert feedback.model_name == "backup2/command-a-03-2025"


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
