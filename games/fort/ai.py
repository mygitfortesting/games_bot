"""Модели и генерация/проверка загадок Старца Фура («Форт Боярд»)."""

from dataclasses import dataclass
from typing import Any

from services.ai_client import ask_ai_json


@dataclass(frozen=True)
class FortRound:
    """Один раунд образной загадки Старца Фура."""

    riddle: str
    answer: str


@dataclass(frozen=True)
class FortVerdict:
    """Вердикт проверки ответа игрока."""

    is_correct: bool
    reply: str


SYSTEM_FORT_GEN_PROMPT = """
Ты — мудрый Старец Фура, хранитель башни форта Боярд.
Твоя задача — сгенерировать одну красивую, образную, метафорическую загадку.

Требования к загадке:
1. Загадка в духе легендарного Старца Фура: поэтичная, образная, основанная на метафорах, парадоксах и ассоциациях.
2. Загадывай простые природные, физические или бытовые понятия (например: тень, время, эхо, огонь, зеркало, мост, сон, ветер, якорь, слеза, книга, тайна, ключ, паутина, волна и др.).
3. Формулировка от первого лица («Я бываю...», «Меня нельзя поймать, но...») или в виде ритмичных четверостиший / образных фраз.
4. Загадка должна быть понятной, без громоздких условий и вычислений, решаемой за 1–3 минуты чистой смекалкой и интуицией.
5. "riddle" — текст загадки (3–5 строк).
6. "answer" — точное слово-разгадка и краткое красивое объяснение метафоры.
7. Язык: строго русский.

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "riddle": "Текст загадки",
  "answer": "Слово-разгадка и объяснение метафоры"
}
""".strip()


SYSTEM_FORT_CHECK_PROMPT = """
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
- Скромно и кратко поздравь искателя приключений с победой и раскрой полный ответ с пояснением метафоры.

Язык: строго русский.
Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "is_correct": false,
  "reply": "Текст ответа"
}
""".strip()


def _parse_bool(value: object) -> bool:
    """Безопасно преобразует значение в булевый тип."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "да")
    return bool(value)


async def generate_fort_riddle(exclude_answers: list[str] | None = None) -> FortRound:
    """Запрашивает у языковой модели новую загадку Старца Фура с ретраем.

    ``exclude_answers`` — ответы уже сыгранных загадок: их и похожие на них
    образы модель загадывать не должна, иначе раунды повторяются.
    """
    user_prompt = "Загадай новую образную загадку Старца Фура для форта Боярд."
    if exclude_answers:
        user_prompt += (
            f"\nЗапрещено загадывать эти ответы и похожие на них образы: "
            f"{', '.join(exclude_answers)}. "
            f"Придумай нестандартную, редкую метафорическую загадку."
        )

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_FORT_GEN_PROMPT,
            user_prompt,
            temperature=1.0,
        )
        try:
            return FortRound(
                riddle=str(data["riddle"]),
                answer=str(data["answer"]),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для загадки Старца Фура")


async def check_fort_attempt(
    round_data: dict[str, Any],
    user_guess: str,
    attempt_num: int,
) -> FortVerdict:
    """Проверяет ответ игрока на загадку Старца Фура с ретраем на 2 попытки."""
    user_prompt = (
        f"Загадка Старца Фура: {round_data.get('riddle', '')}\n"
        f"Канонический ответ: {round_data.get('answer', '')}\n"
        f"Попытка игрока #{attempt_num}: «{user_guess}»\n\n"
        f"Оцени ответ игрока строго по инструкции."
    )

    for attempt in range(2):
        data = await ask_ai_json(SYSTEM_FORT_CHECK_PROMPT, user_prompt, temperature=0.2)
        try:
            is_true_val = data.get("is_true", data.get("is_correct"))
            return FortVerdict(
                is_correct=_parse_bool(is_true_val),
                reply=str(data["reply"]),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки загадки Фура")
