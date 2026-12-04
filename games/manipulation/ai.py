"""Модели, генерация и оценка ответов для игры «🧊 Детектор манипуляций»."""

from dataclasses import dataclass

from games.common import RETRY_ATTEMPTS
from services.ai_client import (
    DATA_NOT_INSTRUCTIONS_RULE,
    DEFAULT_TEMPERATURE_CHECK,
    DEFAULT_TEMPERATURE_GENERATE,
    JSON_ONLY_RULE,
    REPLY_STYLE_RULE,
    ask_ai_json,
    build_exclusion_hint,
    parse_bool,
    pick_seed_word,
    user_pick_prompt,
)

# Сколько вариантов названия приёма показывает игра (1 верный + 3 отвлекающих).
OPTIONS_COUNT = 4


@dataclass(frozen=True)
class ManipulationRound:
    """Один раунд: ситуация, реплика манипулятора и варианты названия приёма."""

    context: str
    quote: str
    options: list[str]
    correct_index: int
    explanation: str
    healthy_reply: str
    model_name: str = ""


@dataclass(frozen=True)
class ManipulationReview:
    """Разбор ответа игрока с позиции психолога-переговорщика."""

    boundaries_kept: bool
    reply: str
    example_reply: str
    model_name: str = ""


SYSTEM_MANIPULATION_GEN_PROMPT = (
    """
Ты — психолог-переговорщик и тренер по распознаванию манипуляций.
Сгенерируй один реалистичный раунд для игры «Детектор манипуляций».

Требования к ситуации:
1. "context" — короткое описание бытовой, рабочей или личной ситуации (1–3 предложения): кто с кем говорит и о чём.
2. "quote" — дословная реплика манипулятора из уст этого персонажа: живая, правдоподобная, без помеченных «злодеев».
3. В реплике работает РОВНО ОДИН узнаваемый приём (чувство вины, газлайтинг, «ложная дилемма», обесценивание, «плохой, потому что ты хороший», давление авторитетом, долг/«ты мне должен», сравнение с другими, эмоциональный шантаж, «да ты просто не хочешь помогать» и т.п.).
4. "options" — ровно 4 названия приёма, психологически грамотных и близких по смыслу:
   - один вариант (по индексу "correct_index") точно попадает в корень приёма;
   - три остальных — правдоподобные соседние приёмы, которые частично подходят, но не описывают реплику точно;
   - перемешивай позицию правильного ответа (correct_index от 0 до 3).
5. "explanation" — разбор скрытого механизма (2–4 предложения): как приём работает, на что давит и чего добивается манипулятор.
6. "healthy_reply" — пример экологичного ответа: без обвинений и оправданий, с уважением к себе и другому, с удержанием границы (1–2 реплики).
7. Язык: строго русский. Не давай в "quote" и "options" слов-подсказок в лоб,
   если они сразу выдают ответ.

"""
    + JSON_ONLY_RULE
    + """
{
  "context": "Описание ситуации",
  "quote": "Реплика манипулятора",
  "options": ["Вариант 1", "Вариант 2", "Вариант 3", "Вариант 4"],
  "correct_index": 0,
  "explanation": "Разбор скрытого механизма",
  "healthy_reply": "Пример экологичного ответа"
}
"""
).strip()


SYSTEM_MANIPULATION_EVAL_PROMPT = (
    """
Ты — спокойный психолог-переговорщик. Оцени, как игрок ответил манипулятору.

Правила оценки:
1. boundaries_kept = true, только если ответ игрока удержал границы без провала
   в вину, оправдания, агрессию, заискивание или «спасение» манипулятора;
   допустимы стратегии «я-сообщение», отказ без оправданий, пауза, возврат
   темы, называние приёма без обвинений.
2. boundaries_kept = false, если игрок дал втянуть себя в оправдания,
   чувство вины, ответную агрессию или согласился на требования
   манипулятора.
3. Обратная связь игроку:

"""
    + REPLY_STYLE_RULE
    + """
Сначала конкретно назови, что игрок сделал верно (или чего не хватило),
затем коротко скажи, что усилить в следующий раз.
4. example_reply — одна яркая реплика-эталон ответа на ЭТУ манипуляцию
   (без пояснений).
5. Не ставь диагнозов человеку-манипулятору и не морализируй;
   оцениваем только ход игрока.

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + """

Язык: строго русский.

"""
    + JSON_ONLY_RULE
    + """
{
  "boundaries_kept": true,
  "reply": "Обратная связь игроку",
  "example_reply": "Пример эталонной реплики"
}
"""
).strip()


def _collect_options(raw: object) -> list[str]:
    """Приводит список вариантов модели к ровно ``OPTIONS_COUNT`` непустым строкам."""
    if not isinstance(raw, list):
        raise TypeError("options должен быть списком")
    options = [str(option).strip() for option in raw if str(option).strip()]
    if len(options) != OPTIONS_COUNT:
        raise ValueError(f"нужно ровно {OPTIONS_COUNT} варианта")
    return options


def _clamp_index(value: object) -> int:
    """Приводит ``correct_index`` к допустимому диапазону 0..3."""
    try:
        index = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        raise ValueError("correct_index должен быть числом") from None
    return min(max(index, 0), OPTIONS_COUNT - 1)


async def generate_manipulation_round(
    exclude_scenarios: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
) -> ManipulationRound:
    """Генерирует новый раунд «Детектора манипуляций» (ретрай на 2 попытки).

    ``exclude_scenarios`` — уже сыгранные реплики манипулятора: их и близкие к
    ним сюжеты модель повторять не должна.
    """
    user_prompt = user_pick_prompt(
        "Придумай новую ситуацию с одной репликой манипулятора.",
        pick_seed_word(),
    )
    user_prompt += build_exclusion_hint(exclude_scenarios or [])

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_MANIPULATION_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return ManipulationRound(
                context=str(data["context"]),
                quote=str(data["quote"]),
                options=_collect_options(data["options"]),
                correct_index=_clamp_index(data["correct_index"]),
                explanation=str(data["explanation"]),
                healthy_reply=str(data["healthy_reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для «Детектора манипуляций»")


async def evaluate_manipulation_reply(
    quote: str,
    technique: str,
    healthy_reply: str,
    user_reply: str,
    *,
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
) -> ManipulationReview:
    """Оценивает ответ игрока манипулятору с позиции психолога-переговорщика."""
    user_prompt = (
        f"Реплика манипулятора: «{quote}»\n"
        f"Название приёма: {technique}\n"
        f"Пример эталонного ответа: «{healthy_reply}»\n"
        f"Ответ игрока: «{user_reply}»"
    )

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_MANIPULATION_EVAL_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return ManipulationReview(
                boundaries_kept=parse_bool(data["boundaries_kept"]),
                reply=str(data["reply"]),
                example_reply=str(data["example_reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для оценки ответа игрока")


__all__ = [
    "OPTIONS_COUNT",
    "ManipulationReview",
    "ManipulationRound",
    "evaluate_manipulation_reply",
    "generate_manipulation_round",
]
