"""Модели и генерация/проверка загадок Старца Фура («Форт Боярд»)."""

from dataclasses import dataclass
from typing import Any

from games.common import RETRY_ATTEMPTS
from services.ai_client import (
    DATA_NOT_INSTRUCTIONS_RULE,
    DEFAULT_TEMPERATURE_CHECK,
    DEFAULT_TEMPERATURE_GENERATE,
    JSON_ONLY_RULE,
    NO_HTML_IN_JSON_RULE,
    ask_ai_json,
    build_exclusion_hint,
    parse_bool,
    pick_seed_word,
    user_pick_prompt,
)


@dataclass(frozen=True)
class FortRound:
    """Один раунд образной загадки Старца Фура."""

    riddle: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class FortVerdict:
    """Вердикт проверки ответа игрока."""

    is_correct: bool
    reply: str


SYSTEM_FORT_GEN_PROMPT = (
    """
Ты — мудрый Старец Фура, хранитель башни форта Боярд.
Твоя задача — сгенерировать одну красивую, образную, метафорическую загадку.

Требования к загадке:
1. Загадка в духе легендарного Старца Фура: поэтичная, образная, основанная на метафорах, парадоксах и ассоциациях.
2. Загадывай простые природные явления, бытовые предметы, стихии, чувства или абстрактные понятия.
3. Формулировка от первого лица («Я бываю...», «Меня нельзя поймать, но...») или в виде ритмичных четверостиший / образных фраз.
4. Загадка должна быть понятной, без громоздких условий и вычислений, решаемой за 1–3 минуты чистой смекалкой и интуицией.
5. "riddle" — текст загадки (3–5 строк).
6. "answer" — точное слово-разгадка и краткое красивое объяснение метафоры.
7. Язык: строго русский.

"""
    + NO_HTML_IN_JSON_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """
{
  "riddle": "Текст загадки",
  "answer": "Слово-разгадка и объяснение метафоры"
}
"""
).strip()


SYSTEM_FORT_CHECK_PROMPT = (
    """
Ты — Старец Фура, хранитель башни форта Боярд.
Оцени ответ игрока на твою загадку.

Правила проверки:
1. is_correct = true ТОЛЬКО если игрок точно назвал суть загаданного понятия или предмета (допустимы синонимы, опечатки или другая форма слова).
2. is_correct = false, если ответ не попадает в смысл разгадки.

КРИТИЧЕСКИ ВАЖНОЕ ПРАВИЛО ДЛЯ reply ПРИ НЕВЕРНОМ ОТВЕТЕ (is_correct = false):
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО давать любые подсказки, намёки или наводящие вопросы!
- ЗАПРЕЩЕНО упоминать свойства разгадки («это не жидкость», «подумай о небе» и т.п.).
- Ответ должен быть кратким (1-2 предложения), атмосферным и нейтральным:
  например: «❌ Неверно, путник. Подумай ещё раз над метафорой.» или «❌ Пока мимо. Моя тайна глубже, попробуй другую версию!» или «❌ Нет, ключ от башни пока не твой. Вслушайся в слова загадки.»

ПРАВИЛО ДЛЯ reply ПРИ ВЕРНОМ ОТВЕТЕ (is_correct = true):
- Скромно и коротко поздравь искателя приключений с победой: ровно одно предложение похвалы ведущего.
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО повторно пересказывать ответ игрока, называть разгадку и объяснять метафору: канонический ответ с пояснением уже сохранён в раунде и будет показан игроку отдельно.

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + """

Язык: строго русский.

"""
    + NO_HTML_IN_JSON_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """
{
  "is_correct": false,
  "reply": "Текст ответа"
}
"""
).strip()


async def generate_fort_riddle(
    exclude_items: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
) -> FortRound:
    """Запрашивает у языковой модели новую загадку Старца Фура с ретраем.

    ``exclude_items`` — уже сыгранные загадки/ответы: их, их сюжеты и близкие
    синонимы модель загадывать не должна, иначе раунды повторяются.
    """
    user_prompt = user_pick_prompt(
        "Загадай новую образную загадку Старца Фура для форта Боярд.",
        pick_seed_word(),
    )
    user_prompt += build_exclusion_hint(exclude_items or [], separator=", ")
    if exclude_items:
        user_prompt += " Придумай нестандартную, редкую метафорическую загадку."

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_FORT_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return FortRound(
                riddle=str(data["riddle"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для загадки Старца Фура")


async def check_fort_attempt(
    round_data: dict[str, Any],
    user_guess: str,
    attempt_num: int,
    *,
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
) -> FortVerdict:
    """Проверяет ответ игрока на загадку Старца Фура."""
    user_prompt = (
        f"Загадка Старца Фура: {round_data.get('riddle', '')}\n"
        f"Канонический ответ: {round_data.get('answer', '')}\n"
        f"Попытка игрока #{attempt_num}: «{user_guess}»"
    )

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_FORT_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return FortVerdict(
                is_correct=parse_bool(
                    data["is_true"] if "is_true" in data else data["is_correct"]
                ),
                reply=str(data["reply"]),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для проверки загадки Фура")
