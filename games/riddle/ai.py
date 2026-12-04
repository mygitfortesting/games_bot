"""Модели и генерация/проверка детективных логических загадок."""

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
class RiddleRound:
    """Один раунд детективной загадки."""

    title: str
    question: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class RiddleVerdict:
    """Вердикт проверки догадки игрока."""

    is_correct: bool
    reply: str


SYSTEM_RIDDLE_GEN_PROMPT = (
    """
Ты — мастер детективных и логических головоломок в стиле интеллектуальных игр («Мозгобойня», классические данетки и микродетективы).
Сгенерируй одну увлекательную детективную или логическую загадку.

Требования к загадке:
1. Загадка должна быть с неочевидной, но железной логической разгадкой.
2. Никакой мистики, никакой нелепой игры слов — разгадка должна опираться на бытовую логику, наблюдательность, физические законы или явные несостыковки в показаниях/ситуации.
3. Формулировка загадки ("question") должна содержать достаточную интригу и все необходимые факты для разгадки.
4. "answer" — чёткий, неоспоримый канонический ответ с понятным логическим объяснением.
5. "title" — ёмкое атмосферное название дела (например: «Тайна запертого кабинета», «Алиби под дождём»).
6. Язык: строго русский.

"""
    + NO_HTML_IN_JSON_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """
{
  "title": "Название дела",
  "question": "Текст интригующей загадки",
  "answer": "Канонический ответ и логическое объяснение"
}
"""
).strip()


SYSTEM_RIDDLE_CHECK_PROMPT = (
    """
Ты — строгий и неподкупный детективный арбитр.
Твоя задача — оценить версию игрока по сравнению с каноническим ответом на загадку.

Правила оценки:
1. is_correct = true ТОЛЬКО если игрок действительно угадал суть разгадки, назвал ключевую причину, несостыковку или улику (пусть и своими словами, кратко или с опечатками).
2. is_correct = false, если версия неверна, поверхностна, частична или ходит вокруг да около без попадания в корень.

КРИТИЧЕСКИ ВАЖНОЕ ПРАВИЛО ДЛЯ reply ПРИ НЕВЕРНОМ ОТВЕТЕ (is_correct = false):
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО давать подсказки, наводки («обрати внимание на время», «подумай о погоде») или опровергать факты («нет, окно было целым»).
- НИКАКИХ НАМЁКОВ НА ПРАВИЛЬНЫЙ ОТВЕТ!
- Ответ должен быть кратким (1-2 предложения), нейтральным и сухим: например, «❌ Неверно. В этой версии не учтена ключевая деталь, думай дальше.» или «❌ Мимо! Логика дела говорит об обратном, попробуй ещё раз.» или «❌ Пока не то. Внимательнее сопоставь условия задачи.»

ПРАВИЛО ДЛЯ reply ПРИ ВЕРНОМ ОТВЕТЕ (is_correct = true):
- Поздравь детектива с блестящим раскрытием дела: ровно одно короткое предложение похвалы.
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО повторять ответ игрока, называть каноническую разгадку и объяснять её: она уже сохранена в раунде и будет показана игроку отдельно.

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
  "reply": "Текст вердикта"
}
"""
).strip()


async def generate_riddle(
    exclude_items: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
) -> RiddleRound:
    """Запрашивает у языковой модели новую логическую загадку с ретраем.

    ``exclude_items`` — уже сыгранные загадки: их сюжеты и близкие синонимы
    повторять запрещено.
    """
    user_prompt = user_pick_prompt(
        "Придумай новую уникальную детективную загадку с железной логикой.",
        pick_seed_word(),
    )
    user_prompt += build_exclusion_hint(exclude_items or [])

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_RIDDLE_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return RiddleRound(
                title=str(data["title"]),
                question=str(data["question"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для детективной загадки")


async def check_riddle_attempt(
    riddle: dict[str, Any],
    user_guess: str,
    attempt_num: int,
    *,
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
) -> RiddleVerdict:
    """Проверяет версию игрока через языковую модель."""
    user_prompt = (
        f"Загадка: {riddle.get('question', '')}\n"
        f"Канонический ответ: {riddle.get('answer', '')}\n"
        f"Номер попытки игрока: {attempt_num}\n"
        f"Версия игрока: «{user_guess}»"
    )

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_RIDDLE_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return RiddleVerdict(
                is_correct=parse_bool(
                    data["is_true"] if "is_true" in data else data["is_correct"]
                ),
                reply=str(data["reply"]),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для проверки версии игрока")
