"""Единый AI-клиент проекта: запросы к OpenRouter через OpenAI-совместимый SDK."""

import json
import os
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

# Бесплатные модели OpenRouter регулярно отвечают 503/429: основной модели мало,
# поэтому по умолчанию пробуем цепочку запасных. Переопределяется через
# переменную окружения AI_FALLBACK_MODELS (список через запятую).
DEFAULT_FALLBACK_MODELS = (
    "gemini-3.5-flash-lite,"
    "gemma-4-26b-a4b-it,"
    "gemma-4-31b-it,"
    "gemini-3.1-flash-lite,"
    "gemini-3.8-flash"
)
# Ошибки, означающие «эта модель сейчас недоступна»: перегрузка (503),
# превышен лимит бесплатной модели (429) и отсутствие модели (404).
# Ждать бессмысленно — сразу берём следующую модель из цепочки.
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (
    openai.InternalServerError,
    openai.RateLimitError,
    openai.NotFoundError,
)

# Таймаут одного запроса: бот не должен зависать на плашке «⏳ Готовлю...».
AI_TIMEOUT_SECONDS = 10.0


def _model_chain() -> list[str]:
    """Собирает цепочку моделей: основная ``AI_MODEL``, затем запасные без дублей."""
    chain = [os.getenv("AI_MODEL", "").strip()]
    fallbacks = os.getenv("AI_FALLBACK_MODELS", DEFAULT_FALLBACK_MODELS)
    chain.extend(model.strip() for model in fallbacks.split(","))
    unique: list[str] = []
    for model in chain:
        if model and model not in unique:
            unique.append(model)
    return unique


async def ask_ai_json(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    """Отправляет запрос в OpenRouter и безопасно парсит JSON-ответ.

    Особенности:
    - при перегрузке (503), исчерпанном лимите (429) или пропавшей модели (404)
      сразу переключается на следующую модель из ``AI_FALLBACK_MODELS``;
    - дважды ретраит запрос, если модель вернула невалидный JSON;
    - вырезает JSON из ответа (лишний текст вокруг ``{...}`` допустим);
    - ``strict=False`` позволяет модели присылать управляющие символы в строках.
    """
    # Клиент создаётся на каждый вызов: проект учебный, это проще и надёжнее.
    # max_retries=0 и короткий timeout нужны, чтобы на перегруженном сервере SDK
    # не тратил время на внутренние повторы: лучше сразу взять следующую модель.
    client = AsyncOpenAI(
        api_key=os.getenv("AI_API_KEY", ""),
        base_url=os.getenv("AI_BASE_URL", ""),
        max_retries=0,
        timeout=AI_TIMEOUT_SECONDS,
    )
    models = _model_chain()
    if not models:
        raise RuntimeError("Не задана переменная окружения AI_MODEL")

    # Последняя ошибка нужна, чтобы отдать её наверх, если не помогла ни одна модель.
    last_error: Exception | None = None

    for model in models:
        for _attempt in range(2):
            messages: list[ChatCompletionMessageParam] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                    response_format={"type": "json_object"},
                )
            except UNAVAILABLE_ERRORS as error:
                # Модель недоступна — не ждём и переходим к следующей.
                last_error = error
                break
            raw = response.choices[0].message.content or "{}"
            # Вырезаем кусок от первого "{" до последнего "}": модели любят
            # оборачивать JSON в пояснительный текст или markdown-блоки.
            start = raw.find("{")
            end = raw.rfind("}")
            cleaned = raw[start : end + 1] if start != -1 and end != -1 else raw

            try:
                return json.loads(cleaned, strict=False)
            except json.JSONDecodeError as error:
                # Вторая неудача подряд — пробуем следующую модель из цепочки.
                last_error = error
                if _attempt == 1:
                    break

    if last_error is not None:
        raise last_error
    raise RuntimeError("Не удалось получить корректный JSON от модели")
