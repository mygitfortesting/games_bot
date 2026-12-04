from dataclasses import dataclass

from games.common import RETRY_ATTEMPTS
from services.ai_client import (
    DATA_NOT_INSTRUCTIONS_RULE,
    DEFAULT_TEMPERATURE_CHECK,
    DEFAULT_TEMPERATURE_GENERATE,
    JSON_ONLY_RULE,
    REPLY_STYLE_RULE,
    ask_ai_json,
)


@dataclass(frozen=True)
class CourageRound:
    """Кейс «Тренажёра смелости»: реплика клиента, ограничение и задание."""

    client_phrase: str
    hidden_contradiction: str
    constraint: str
    task: str
    model_name: str = ""


@dataclass(frozen=True)
class CourageFeedback:
    """Оценка супервизора: три шкалы 1..10 и текстовый разбор."""

    unexpectedness: int  # 1..10
    contradiction_hit: int  # 1..10
    contact_dosage: int  # 1..10
    review: str  # разбор хода игрока
    example_reply: str  # пример сильной провокативной реплики
    model_name: str = ""  # кто именно оценивал ход


SYSTEM_COURAGE_GEN_PROMPT = (
    """
Ты — супервизор и мастер провокативной психологии (школа Фрэнка Фарелли).
Сгенерируй короткое упражнение для игры «Тренажёр смелости».

Сгенерируй:
1. Короткую живую реплику клиента (убедительную, с рационализацией).
2. Скрытое противоречие (вторичную выгоду или самообман, не раскрывай
   в самой реплике).
3. Игровое ограничение (например: «без вопросов», «довести до абсурда»,
   «максимум 15 слов», «через метафору»).
4. Короткое задание игроку.

Правила:
- Без слов-подсказок в лоб («я боюсь», «я должен», «мне стыдно»).
- Язык: русский.

"""
    + JSON_ONLY_RULE
    + """
{
  "client_phrase": "реплика клиента",
  "hidden_contradiction": "в чём скрытое противоречие",
  "constraint": "игровое ограничение",
  "task": "задание игроку"
}
"""
).strip()

SYSTEM_COURAGE_EVAL_PROMPT = (
    """
Ты — супервизор провокативной терапии (школа Фрэнка Фарелли).
Оцени ответ игрока на реплику клиента с учётом скрытого противоречия
и игрового ограничения.

Оцени со всей строгостью от 1 до 10:
- unexpectedness: неожиданность и ломка привычного сценария клиента.
- contradiction_hit: точность попадания в скрытое противоречие
  и вторичную выгоду.
- contact_dosage: тепло, юмор и безопасная дозировка
  (без токсичности и прямого осуждения).

"""
    + REPLY_STYLE_RULE
    + """
Поле example_reply — одна яркая провокативная реплика в духе Фарелли.

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + """

Язык: русский.

"""
    + JSON_ONLY_RULE
    + """
{
  "unexpectedness": 7,
  "contradiction_hit": 8,
  "contact_dosage": 6,
  "review": "Короткий разбор: что сработало, соблюдено ли ограничение
  и где можно усилить.",
  "example_reply": "Пример яркой провокативной реплики в духе Фарелли."
}
"""
).strip()


async def generate_courage_round(
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
) -> CourageRound:
    """Генерирует кейс для «Тренажёра смелости» (с ретраем на 2 попытки)."""
    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_COURAGE_GEN_PROMPT,
            "Сгенерируй новый уникальный кейс.",
            temperature=temperature,
        )
        try:
            return CourageRound(
                client_phrase=data["client_phrase"],
                hidden_contradiction=data["hidden_contradiction"],
                constraint=data["constraint"],
                task=data["task"],
                model_name=str(data.get("_model", "")),
            )
        except KeyError:
            continue

    raise RuntimeError("Некорректная структура JSON для генерации «Тренажёра смелости»")


async def evaluate_courage_reply(
    round_data: dict,
    user_reply: str,
    *,
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
) -> CourageFeedback:
    """Оценивает провокативную реплику игрока."""
    user_prompt = (
        f"Реплика клиента: {round_data['client_phrase']}\n"
        f"Скрытое противоречие: {round_data['hidden_contradiction']}\n"
        f"Игровое ограничение: {round_data['constraint']}\n"
        f"Задание: {round_data['task']}\n\n"
        f"Ответ игрока: {user_reply}"
    )
    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_COURAGE_EVAL_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            # Числовые шкалы приходят строками/float — приводим к int явно.
            return CourageFeedback(
                unexpectedness=int(data["unexpectedness"]),
                contradiction_hit=int(data["contradiction_hit"]),
                contact_dosage=int(data["contact_dosage"]),
                review=data["review"],
                example_reply=data["example_reply"],
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для оценки ответа")
