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
    """Минимальный мок ответа aiohttp: тело, статус и лог обращений к text()."""

    def __init__(self, body: str = "ok", status: int = 200) -> None:
        self.text = AsyncMock(return_value=body)
        self.status = status


class FakeSession:
    """Мок ClientSession: запоминает вызовы post и параметры запроса."""

    def __init__(
        self, error: Exception | None = None, response: FakeResponse | None = None
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error = error
        self.response = response or FakeResponse()
        self.timeout: Any = None

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def post(self, url: str, **kwargs: Any) -> Any:
        """Возвращает объект-контекст с методом text()."""
        if self.error is not None:
            raise self.error
        self.calls.append({"url": url, **kwargs})
        response = self.response

        class _Ctx:
            async def __aenter__(self_inner) -> FakeResponse:
                return response

            async def __aexit__(self_inner, *args: Any) -> None:
                return None

        return _Ctx()


def fake_session_factory(session: FakeSession) -> Any:
    """Возвращает фабрику ClientSession, всегда отдающую один и тот же мок."""

    def factory(**kwargs: Any) -> FakeSession:
        session.timeout = kwargs.get("timeout")
        return session

    return factory


async def test_silent_mode_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Без Api-Key нет сетевых запросов, а хендлер всё равно вызывается."""
    monkeypatch.delenv("GRASPIL_API_KEY", raising=False)
    monkeypatch.delenv("GRASPIL_RESOURCE_KEY", raising=False)
    middleware = GraspilMiddleware()
    assert middleware.api_key == ""
    assert middleware.resource_key == ""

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
    # Без GRASPIL_RESOURCE_KEY в заголовках только Content-Type и Api-Key.
    assert call["headers"] == {
        "Content-Type": "application/json",
        "Api-Key": "secret",
    }
    assert "Resource-Key" not in call["headers"]
    payload = call["json"]
    assert isinstance(payload, list)
    assert len(payload) == 1
    assert payload[0]["update"]["update_id"] == 100500
    assert payload[0]["update"]["message"]["text"] == "/start"
    # Дата — ISO-8601 с миллисекундами в UTC ("+00:00").
    assert len(payload[0]["date"]) == len("2024-01-01T00:00:00.000+00:00")


async def test_reads_resource_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Отдельный GRASPIL_RESOURCE_KEY уходит в заголовке Resource-Key."""
    monkeypatch.setenv("GRASPIL_API_KEY", "api-key")
    monkeypatch.setenv("GRASPIL_RESOURCE_KEY", "res-key")
    middleware = GraspilMiddleware()
    assert middleware.resource_key == "res-key"

    handler = AsyncMock(return_value=None)
    session = FakeSession()
    with patch(
        "services.analytics.ClientSession", side_effect=fake_session_factory(session)
    ):
        await middleware(handler, make_update(), {})
        await asyncio.gather(*middleware._tasks)

    assert session.calls[0]["headers"] == {
        "Content-Type": "application/json",
        "Api-Key": "api-key",
        "Resource-Key": "res-key",
    }


async def test_api_key_with_resource_suffix_is_kept_as_is() -> None:
    """Ключ формата "ключ:ресурс" целиком передаётся в Api-Key."""
    middleware = GraspilMiddleware(api_key=" key:resource ")
    assert middleware.api_key == "key:resource"

    session = FakeSession()
    with patch(
        "services.analytics.ClientSession", side_effect=fake_session_factory(session)
    ):
        await middleware._send_update({"update_id": 1})

    assert session.calls[0]["headers"]["Api-Key"] == "key:resource"
    assert "Resource-Key" not in session.calls[0]["headers"]


async def test_logs_success_status(caplog: pytest.LogCaptureFixture) -> None:
    """Ответ со статусом < 400 логируется как info."""
    middleware = GraspilMiddleware(api_key="secret")
    session = FakeSession(response=FakeResponse(body="accepted", status=202))

    with (
        patch("services.analytics.ClientSession", return_value=session),
        caplog.at_level("INFO", logger="services.analytics"),
    ):
        await middleware._send_update({"update_id": 1})

    assert session.response.text.await_count == 1
    assert "Graspil принял апдейт (202)" in caplog.text
    assert "отклонил" not in caplog.text


async def test_logs_warning_with_body_on_error_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ответ со статусом >= 400 логируется как warning вместе с телом."""
    middleware = GraspilMiddleware(api_key="secret")
    session = FakeSession(response=FakeResponse(body="invalid api key", status=401))

    with (
        patch("services.analytics.ClientSession", return_value=session),
        caplog.at_level("INFO", logger="services.analytics"),
    ):
        await middleware._send_update({"update_id": 1})

    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "Graspil отклонил запрос (401): invalid api key" in caplog.text
    assert "принял" not in caplog.text


async def test_network_error_does_not_break_handler(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Сетевая ошибка в фоновой отправке не мешает хендлеру вернуть результат."""
    middleware = GraspilMiddleware(api_key="secret")
    handler = AsyncMock(return_value="ok")
    session = FakeSession(error=ConnectionError("сеть упала"))

    with (
        patch(
            "services.analytics.ClientSession",
            side_effect=fake_session_factory(session),
        ),
        caplog.at_level("WARNING", logger="services.analytics"),
    ):
        result = await middleware(handler, make_update(), {})
        await asyncio.gather(*middleware._tasks)

    assert result == "ok"
    handler.assert_awaited_once()
    assert "Не удалось отправить апдейт в Graspil: сеть упала" in caplog.text


async def test_send_error_inside_session_is_swallowed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Исключение внутри самого запроса post() тоже проглатывается."""
    middleware = GraspilMiddleware(api_key="secret")
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    session.post = MagicMock(side_effect=TimeoutError("таймаут"))

    with (
        patch("services.analytics.ClientSession", return_value=session),
        caplog.at_level("WARNING", logger="services.analytics"),
    ):
        await middleware._send_update({"update_id": 1})

    session.post.assert_called_once()
    assert "Не удалось отправить апдейт в Graspil: таймаут" in caplog.text
