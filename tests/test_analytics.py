"""Тесты аналитики Graspil: тихий режим, формат запроса и устойчивость к ошибкам."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import Update

from services.analytics import GRASPIL_BATCH_URL, GraspilMiddleware


def make_update() -> Update:
    """Собирает минимальный валидный Update (message с текстом)."""
    return Update.model_validate(
        {
            "update_id": 100500,
            "message": {
                "message_id": 1,
                "date": 1700000000,
                "chat": {"id": 42, "type": "private"},
                "from": {"id": 42, "is_bot": False, "first_name": "Аня"},
                "text": "/start",
            },
        }
    )


class FakeResponse:
    """Минимальный мок ответа aiohttp: умеет читать тело через text()."""

    def __init__(self) -> None:
        self.text = AsyncMock(return_value="ok")


class FakeSession:
    """Мок ClientSession: запоминает вызовы post и параметры запроса."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error = error
        self.timeout: Any = None

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        """Возвращает объект-контекст с методом text()."""
        if self.error is not None:
            raise self.error
        self.calls.append({"url": url, **kwargs})
        response = FakeResponse()

        class _Ctx:
            async def __aenter__(self_inner) -> FakeResponse:
                return response

            async def __aexit__(self_inner, *args: Any) -> None:
                return None

        return _Ctx()  # type: ignore[return-value]


def fake_session_factory(session: FakeSession) -> Any:
    """Возвращает фабрику ClientSession, всегда отдающую один и тот же мок."""

    def factory(**kwargs: Any) -> FakeSession:
        session.timeout = kwargs.get("timeout")
        return session

    return factory


async def test_silent_mode_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Без Api-Key нет сетевых запросов, а хендлер всё равно вызывается."""
    monkeypatch.delenv("GRASPIL_API_KEY", raising=False)
    middleware = GraspilMiddleware()
    assert middleware.api_key == ""

    handler = AsyncMock(return_value="result")
    session = FakeSession()
    with patch(
        "services.analytics.ClientSession", side_effect=fake_session_factory(session)
    ):
        result = await middleware(handler, make_update(), {})

    assert result == "result"
    handler.assert_awaited_once()
    assert session.calls == []


async def test_silent_mode_for_empty_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустой/пробельный ключ тоже трактуется как тихий режим."""
    monkeypatch.setenv("GRASPIL_API_KEY", "   ")
    middleware = GraspilMiddleware()
    assert middleware.api_key == ""

    handler = AsyncMock(return_value=None)
    await middleware(handler, make_update(), {})
    handler.assert_awaited_once()


async def test_sends_batch_update_in_background() -> None:
    """Апдейт уходит на send-batch-update с нужными заголовками и телом."""
    middleware = GraspilMiddleware(api_key="secret")
    handler = AsyncMock(return_value="handled")
    session = FakeSession()

    with patch(
        "services.analytics.ClientSession", side_effect=fake_session_factory(session)
    ):
        result = await middleware(handler, make_update(), {})
        # Дожидаемся фоновых задач, чтобы проверить отправленный запрос.
        await asyncio.gather(*middleware._tasks)

    assert result == "handled"
    handler.assert_awaited_once()
    assert len(session.calls) == 1

    call = session.calls[0]
    assert call["url"] == GRASPIL_BATCH_URL
    assert call["headers"] == {
        "Content-Type": "application/json",
        "Api-Key": "secret",
    }
    payload = call["json"]
    assert isinstance(payload, list)
    assert len(payload) == 1
    assert payload[0]["update"]["update_id"] == 100500
    assert payload[0]["update"]["message"]["text"] == "/start"
    # Дата — ISO-8601 с миллисекундами в UTC ("+00:00").
    assert len(payload[0]["date"]) == len("2024-01-01T00:00:00.000+00:00")


async def test_network_error_does_not_break_handler() -> None:
    """Сетевая ошибка в фоновой отправке не мешает хендлеру вернуть результат."""
    middleware = GraspilMiddleware(api_key="secret")
    handler = AsyncMock(return_value="ok")
    session = FakeSession(error=ConnectionError("сеть упала"))

    with patch(
        "services.analytics.ClientSession", side_effect=fake_session_factory(session)
    ):
        result = await middleware(handler, make_update(), {})
        await asyncio.gather(*middleware._tasks)

    assert result == "ok"
    handler.assert_awaited_once()


async def test_send_error_inside_session_is_swallowed() -> None:
    """Исключение внутри самого запроса post() тоже проглатывается."""
    middleware = GraspilMiddleware(api_key="secret")
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    session.post = MagicMock(side_effect=TimeoutError("таймаут"))

    with patch("services.analytics.ClientSession", return_value=session):
        await middleware._send_update({"update_id": 1})

    session.post.assert_called_once()
