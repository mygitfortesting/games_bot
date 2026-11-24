"""Модели, генерация и проверка вопросов паб-квиза «🧠 Мозгобойня»."""

from dataclasses import dataclass
from typing import Any

from services.ai_client import ask_ai_json, pick_seed_word


@dataclass(frozen=True)
class MozgRound:
    """Один раунд «Мозгобойни»: категория, вопрос и ответ с разбором."""

    category: str
    question: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class MozgVerdict:
    """Вердикт проверки версии игрока."""

    is_correct: bool
    reply: str


SYSTEM_MOZG_GEN_PROMPT = """
Ты — харизматичный ведущий интеллектуального паб-квиза «Мозгобойня».
Твоя задача — придумать один яркий и неожиданный вопрос для стола игроков.

Формат вопроса (выбери один):
1. «📦 Чёрный ящик» — ведущий описывает свойства некоего предмета или понятия, спрятанного в чёрном ящике, но НЕ называет его.
2. «🔗 Что объединяет?» — перечисляются 3–4 на первый взгляд несвязанных факта, а игрок должен найти скрытую общую связь.
3. «💡 Логика и эрудиция» — каверзный вопрос на смекалку, ассоциации, игру слов или нестандартное мышление.

Требования к вопросу:
1. Решается чистым размышлением и общими знаниями, без узкоспециальной зубрёжки и без многоступенчатых вычислений.
2. Один однозначный ответ: его можно назвать своими словами, и он не допускает спора.
3. В тексте вопроса НЕТ подсказок, пояснений и намёков на ответ — только условия задачи.
4. Стиль живой, ироничный, по-настоящему квизовый; объём — 1–5 предложений.
5. "category" — строго один из трёх ярлыков: «📦 Чёрный ящик», «🔗 Что объединяет?», «💡 Логика и эрудиция».
6. "answer" — точный ответ и короткое увлекательное объяснение (2–4 предложения), почему это так.
7. Язык: строго русский.

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "category": "📦 Чёрный ящик",
  "question": "Текст вопроса",
  "answer": "Точный ответ и увлекательный разбор"
}
""".strip()


SYSTEM_MOZG_CHECK_PROMPT = """
Ты — строгий, но доброжелательный ведущий паб-квиза «Мозгобойня».
Оцени версию игрока по отношению к каноническому ответу.

Правила проверки:
1. is_correct = true, если игрок передал суть ответа, даже своими словами, с синонимами, опечатками или другой формой слова.
2. is_correct = false, если версия не попадает в суть ответа или названа только часть без ключевой идеи.

КРИТИЧЕСКИ ВАЖНОЕ ПРАВИЛО ДЛЯ reply ПРИ НЕВЕРНОМ ОТВЕТЕ (is_correct = false):
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО давать подсказки, намёки, наводящие вопросы и любые детали правильного ответа!
- ЗАПРЕЩЕНО повторять или уточнять условия вопроса.
- Ответ — одна короткая нейтральная фраза, например: «❌ Неверно, думай дальше» или «Пока мимо — попробуй другую версию» или «❌ Мимо. Ещё одна мысль?».

ПРАВИЛО ДЛЯ reply ПРИ ВЕРНОМ ОТВЕТЕ (is_correct = true):
- Поздравь игрока как ведущий квиза: ровно одно короткое предложение похвалы.
- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО повторять ответ игрока, называть канонический ответ и давать разбор: он уже сохранён в раунде и будет показан игроку отдельно.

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


async def generate_mozg_round(exclude_items: list[str] | None = None) -> MozgRound:
    """Запрашивает у языковой модели новый вопрос «Мозгобойни» с ретраем.

    ``exclude_items`` — уже сыгранные вопросы: их темы и близкие синонимы
    повторять запрещено.
    """
    seed_word = pick_seed_word()
    user_prompt = (
        "Придумай новый каверзный вопрос для паб-квиза «Мозгобойня». "
        f"Творческий импульс для темы (не обязательно использовать буквально): "
        f"«{seed_word}»."
    )
    if exclude_items:
        user_prompt += (
            "\nСТРОГИЙ ЗАПРЕТ: не повторяй эти уже сыгранные вопросы, их темы, "
            "факты и близкие к ним синонимы: "
            f"{'; '.join(exclude_items)}."
        )

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_MOZG_GEN_PROMPT,
            user_prompt,
            temperature=1.0,
        )
        try:
            return MozgRound(
                category=str(data["category"]),
                question=str(data["question"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для вопроса «Мозгобойни»")


async def check_mozg_attempt(
    round_data: dict[str, Any],
    user_guess: str,
    attempt_num: int,
) -> MozgVerdict:
    """Проверяет версию игрока через языковую модель с ретраем на 2 попытки."""
    user_prompt = (
        f"Категория вопроса: {round_data.get('category', '')}\n"
        f"Вопрос: {round_data.get('question', '')}\n"
        f"Канонический ответ: {round_data.get('answer', '')}\n"
        f"Попытка игрока #{attempt_num}: «{user_guess}»\n\n"
        f"Оцени версию игрока строго по инструкции."
    )

    for attempt in range(2):
        data = await ask_ai_json(SYSTEM_MOZG_CHECK_PROMPT, user_prompt, temperature=0.2)
        try:
            is_true_val = data.get("is_correct", data.get("is_true"))
            return MozgVerdict(
                is_correct=_parse_bool(is_true_val),
                reply=str(data["reply"]),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки «Мозгобойни»")
