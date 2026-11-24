"""Единый AI-клиент проекта: основной Google AI Studio + резервный OpenRouter."""

import json
import os
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

# Бесплатные модели Google AI Studio регулярно отвечают 503/429: основной модели мало,
# поэтому по умолчанию пробуем цепочку запасных. Переопределяется через
# переменную окружения AI_FALLBACK_MODELS (список через запятую).
DEFAULT_FALLBACK_MODELS = (
    "gemini-3.5-flash-lite,"
    "gemini-3.1-flash-lite,"
    "gemma-4-26b-a4b-it,"
    "gemma-4-31b-it,"
    "gemini-3.8-flash"
)

# Ошибки, означающие «эта модель сейчас недоступна»: перегрузка (503),
# превышен лимит бесплатной модели (429), некорректный запрос (400: модель не
# поддерживает json_object или system-роль), отсутствие модели (404) или таймаут.
# Ждать бессмысленно — сразу берём следующую модель из цепочки.
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (
    openai.InternalServerError,
    openai.RateLimitError,
    openai.BadRequestError,
    openai.NotFoundError,
    openai.APITimeoutError,
    openai.APIConnectionError,
)

# Таймаут одного запроса: бот не должен зависать на плашке «⏳ Готовлю...».
AI_TIMEOUT_SECONDS = 10.0

# Настройки резервного провайдера (OpenRouter) на случай сбоя всех основных моделей.
DEFAULT_BACKUP_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_BACKUP_MODEL = "openrouter/free"


def _model_chain() -> list[str]:
    """Собирает цепочку моделей: основная ``AI_MODEL``, затем запасные без дублей."""
    chain = [os.getenv("AI_MODEL", "").strip()]
    fallbacks = os.getenv("AI_FALLBACK_MODELS") or DEFAULT_FALLBACK_MODELS
    chain.extend(model.strip() for model in fallbacks.split(","))
    unique: list[str] = []
    for model in chain:
        if model and model not in unique:
            unique.append(model)
    return unique


async def _try_provider(
    *,
    api_key: str,
    base_url: str,
    models: list[str],
    system_prompt: str,
    user_prompt: str,
    temperature: float,
) -> tuple[dict[str, Any] | None, Exception | None]:
    """Пробует получить валидный JSON от списка моделей одного провайдера."""
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        max_retries=0,
        timeout=AI_TIMEOUT_SECONDS,
    )
    last_error: Exception | None = None

    for model in models:
        for attempt in range(2):
            messages: list[ChatCompletionMessageParam] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                    response_format={"type": "json_object"},
                    temperature=temperature,
                )
            except UNAVAILABLE_ERRORS as error:
                # Модель недоступна или зависла — не ждём и переходим к следующей.
                last_error = error
                break

            raw = response.choices[0].message.content or "{}"
            start = raw.find("{")
            end = raw.rfind("}")
            cleaned = raw[start : end + 1] if start != -1 and end != -1 else raw

            try:
                return json.loads(cleaned, strict=False), None
            except json.JSONDecodeError as error:
                last_error = error
                if attempt == 1:
                    break

    return None, last_error


async def ask_ai_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.8,
) -> dict[str, Any]:
    """Отправляет запрос к ИИ (Google AI Studio -> резерв OpenRouter) и парсит JSON.

    ``temperature`` задаёт «креативность» модели: ниже — стабильнее и точнее
    (проверка ответов), выше — разнообразнее (генерация загадок и раундов).
    """
    models = _model_chain()
    if not models:
        raise RuntimeError("Не задана переменная окружения AI_MODEL")

    # 1. Сначала идём по всем моделям основного провайдера (Google AI Studio).
    result, last_error = await _try_provider(
        api_key=os.getenv("AI_API_KEY", ""),
        base_url=os.getenv("AI_BASE_URL", ""),
        models=models,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=temperature,
    )
    if result is not None:
        return result

    # 2. Если ни одна основная модель не ответила — пробуем резервный OpenRouter.
    backup_key = os.getenv("BACKUP_AI_API_KEY", "").strip()
    if backup_key:
        backup_url = (
            os.getenv("BACKUP_AI_BASE_URL") or DEFAULT_BACKUP_BASE_URL
        ).strip()
        backup_models = [
            m.strip()
            for m in (os.getenv("BACKUP_AI_MODEL") or DEFAULT_BACKUP_MODEL).split(",")
            if m.strip()
        ]
        backup_result, backup_error = await _try_provider(
            api_key=backup_key,
            base_url=backup_url,
            models=backup_models,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
        )
        if backup_result is not None:
            return backup_result
        if backup_error is not None:
            last_error = backup_error

    if last_error is not None:
        raise last_error
    raise RuntimeError("Не удалось получить корректный JSON от модели")
