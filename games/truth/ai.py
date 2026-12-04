"""Модели и генерация раундов для игры «✅❌ Правда или ложь»."""

from dataclasses import dataclass

from games.common import RETRY_ATTEMPTS
from services.ai_client import (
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
class TruthRound:
    """Один раунд игры «Правда или ложь», полученный от языковой модели."""

    topic: str
    statement: str
    is_true: bool
    explanation: str
    model_name: str = ""


SYSTEM_TRUTH_PROMPT = (
    """
Ты — эрудированный и остроумный ведущий интеллектуальной блиц-викторины «Правда или ложь».
Твоя задача — сгенерировать один захватывающий раунд на заданную тему.

Критически важные правила:
1. Сгенерируй ровно ОДНО утверждение по указанной теме: это должен быть либо реальный удивительный малоизвестный факт (is_true: true), либо очень искусная, правдоподобная выдумка (is_true: false).
2. Баланс: чередуй правду и ложь (вероятность правды и лжи должна быть примерно 50/50).
3. Требования к качеству выдумки (если is_true: false):
   - Ложь должна звучать абсолютно достоверно, убедительно и реалистично.
   - СТРОГО ЗАПРЕЩЕНЫ нелепицы, абсурдные фейки и очевидные сказки.
   - Опирайся на популярные заблуждения, правдоподобные детали, созвучные исторические или научные контексты.
4. Требования к правде (если is_true: true):
   - Факт не должен быть банальным или общеизвестным.
   - Выбирай контринтуитивные, парадоксальные факты, в которые сложно поверить с первого взгляда.
5. "explanation" — короткое (2–3 предложения), живое и познавательное пояснение: почему это правда или как всё обстоит на самом деле, если утверждение ложно.
6. Язык: русский.

"""
    + NO_HTML_IN_JSON_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """
{
  "statement": "Текст утверждения",
  "is_true": true,
  "explanation": "Короткое увлекательное пояснение."
}
"""
).strip()


# Уточнения для отдельных тем: что именно брать за основу фактов и выдумок.
TOPIC_FOCUS: dict[str, str] = {
    "🏕 Выживание в дикой природе": (
        "реальные правила выживания в лесу, горах, на реке и в экстремальных условиях "
        "(ориентирование, переохлаждение и холод, поиск воды, дикие животные, снаряжение, "
        "разведение огня) и опасные, но популярные мифы о выживании, которые могут навредить"
    ),
    "💋 Секс и отношения": (
        "яркие и неочевидные научные факты и распространённые мифы из сексологии, биологии, "
        "психологии отношений и истории — в духе научно-популярного квиза, деликатно и без пошлости"
    ),
    "🎭 Язык тела и ложь": (
        "факты и мифы о невербалике, микровыражениях, жестах, зрительном контакте, "
        "полиграфе и психологии обмана (что наука реально подтверждает, а что — поп-миф)"
    ),
}


def _topic_hint(topic: str) -> str:
    """Добавляет к теме уточнение по фокусу, если оно задано."""
    focus = TOPIC_FOCUS.get(topic.strip())
    return f" Фокус темы: {focus}." if focus else ""


async def generate_truth_round(
    topic: str,
    exclude_items: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
) -> TruthRound:
    """Запрашивает у языковой модели новый раунд игры «Правда или ложь».

    Выполняет две попытки запроса на случай сбоя структуры ответа модели.
    ``exclude_items`` — уже сыгранные утверждения: их и близкие синонимы
    повторять запрещено.
    """
    user_prompt = user_pick_prompt(
        f"<b>Тема:</b> {topic}.{_topic_hint(topic)} Сгенерируй новый раунд "
        "(случайно выбери, правда или правдоподобная выдумка).",
        pick_seed_word(),
    )
    user_prompt += build_exclusion_hint(exclude_items or [])

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_TRUTH_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return TruthRound(
                topic=topic,
                statement=str(data["statement"]),
                is_true=parse_bool(data["is_true"]),
                explanation=str(data["explanation"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для игры «Правда или ложь»")
