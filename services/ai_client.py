"""Единый AI-клиент проекта: запросы к OpenRouter через OpenAI-совместимый SDK."""

import json
import os
from typing import Any

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam


async def ask_ai_json(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    """Отправляет запрос в OpenRouter и безопасно парсит JSON-ответ.

    Особенности:
    - дважды ретраит запрос, если модель вернула невалидный JSON;
    - вырезает JSON из ответа (лишний текст вокруг ``{...}`` допустим);
    - ``strict=False`` позволяет модели присылать управляющие символы в строках.
    """
    # Клиент создаётся на каждый вызов: проект учебный, это проще и надёжнее.
    client = AsyncOpenAI(
        api_key=os.getenv("AI_API_KEY", ""),
        base_url=os.getenv("AI_BASE_URL", ""),
    )
    model = os.getenv("AI_MODEL", "")

    for attempt in range(2):
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        response = await client.chat.completions.create(
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content or "{}"
        # Вырезаем кусок от первого "{" до последнего "}": модели любят
        # оборачивать JSON в пояснительный текст или markdown-блоки.
        start = raw.find("{")
        end = raw.rfind("}")
        cleaned = raw[start : end + 1] if start != -1 and end != -1 else raw

        try:
            return json.loads(cleaned, strict=False)
        except json.JSONDecodeError:
            # На последней попытке отдаём ошибку наружу, иначе — новый запрос.
            if attempt == 1:
                raise

    raise RuntimeError("Не удалось получить корректный JSON от модели")
