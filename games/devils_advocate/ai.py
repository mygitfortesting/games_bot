"""Логика ИИ для игры «🎭 Адвокат дьявола»: споры и финальный разбор."""

from dataclasses import dataclass
from typing import Any

from services.ai_client import ask_ai_json

# Максимум раундов спора: после третьего ответа игрока идёт финальный разбор.
MAX_ROUNDS = 3

SYSTEM_DEVIL_COUNTER_PROMPT = """
Ты — «Адвокат дьявола»: остроумный, холодный, логичный провокатор-интеллектуал
в духе провокативной психологии. Игрок заявил тезис, ты проверяешь его на прочность.

Твоя задача:
1. Найди в словах игрока самую слабую точку, иллюзию или скрытую выгоду.
2. Задай ОДИН точный контр-аргумент или провокационный вопрос по этой точке.

Правила:
- 2–4 коротких предложения, не больше.
- Без оскорблений, без морализаторства, без лекций и без похвалы.
- Не соглашайся и не подыгрывай: твоя роль — аккуратно расшатать позицию.
- Язык: русский.

Верни ответ СТРОГО в формате JSON:
{
  "counter": "контр-аргумент или провокационный вопрос",
  "weak_point": "найденная слабая точка одним предложением"
}
""".strip()

SYSTEM_DEVIL_FINAL_PROMPT = """
Ты — «Адвокат дьявола»: остроумный, холодный, логичный провокатор-интеллектуал
в духе провокативной психологии. Спор окончен, дай игроку короткий разбор его стойкости.

Разбери по трём пунктам:
1. strong: где позиция игрока звучала твёрдо.
2. weak: где проскочили оправдания или эмоции вместо опоры.
3. strong_reply: один вариант сильного, спокойного ответа на исходный тезис.

Правила:
- Каждый пункт — 1–2 коротких предложения, без лекций и морализаторства.
- Без оскорблений; тон уважительный, но честный и точный.
- Язык: русский.

Верни ответ СТРОГО в формате JSON:
{
  "strong": "где позиция звучала твёрдо",
  "weak": "где проскочили оправдания или эмоции",
  "strong_reply": "пример сильного спокойного ответа"
}
""".strip()

SYSTEM_DEVIL_THESIS_PROMPT = """
Ты придумываешь случайные жизненные и рабочие тезисы для спора в игре
«Адвокат дьявола». Тезис — короткое личное убеждение игрока (одно предложение):
про работу, границы, деньги, отношения, страх ошибиться и похожие темы.

Правила:
- Тезис сформулирован от первого лица, как убеждение конкретного человека.
- Одно предложение, без объяснений и без кавычек.
- Язык: русский.

Верни ответ СТРОГО в формате JSON:
{
  "thesis": "текст тезиса"
}
""".strip()


@dataclass(frozen=True)
class DevilCounter:
    """Контр-аргумент адвоката дьявола на реплику игрока."""

    counter: str
    weak_point: str
    model_name: str = ""


@dataclass(frozen=True)
class DevilVerdict:
    """Финальный разбор стойкости позиции игрока."""

    strong: str
    weak: str
    strong_reply: str
    model_name: str = ""


def _dialog_history_prompt(thesis: str, history: list[str]) -> str:
    """Пользовательский промпт: тезис игрока и история реплик спора."""
    lines = [f"Тезис игрока: {thesis}"]
    for index, item in enumerate(history, start=1):
        lines.append(f"{index}. {item}")
    return "\n".join(lines)


async def generate_devil_counter(thesis: str, history: list[str]) -> DevilCounter:
    """Один раунд спора: слабая точка и точный контр-аргумент адвоката."""
    user_prompt = _dialog_history_prompt(thesis, history)
    for attempt in range(2):
        data: dict[str, Any] = await ask_ai_json(
            SYSTEM_DEVIL_COUNTER_PROMPT, user_prompt, temperature=0.9
        )
        try:
            return DevilCounter(
                counter=str(data["counter"]),
                weak_point=str(data["weak_point"]),
                model_name=str(data.get("_model", "")),
            )
        except KeyError:
            if attempt == 1:
                raise
    raise RuntimeError("Некорректная структура JSON для контр-аргумента")


async def generate_devil_verdict(thesis: str, history: list[str]) -> DevilVerdict:
    """Финальный разбор: твёрдость, оправдания и пример сильного ответа."""
    user_prompt = _dialog_history_prompt(thesis, history)
    for attempt in range(2):
        data: dict[str, Any] = await ask_ai_json(
            SYSTEM_DEVIL_FINAL_PROMPT, user_prompt, temperature=0.5
        )
        try:
            return DevilVerdict(
                strong=str(data["strong"]),
                weak=str(data["weak"]),
                strong_reply=str(data["strong_reply"]),
                model_name=str(data.get("_model", "")),
            )
        except KeyError:
            if attempt == 1:
                raise
    raise RuntimeError("Некорректная структура JSON для финального разбора")


async def generate_random_thesis() -> str:
    """Случайный жизненный или рабочий тезис для кнопки «🎲 Случайный тезис»."""
    data: dict[str, Any] = await ask_ai_json(
        SYSTEM_DEVIL_THESIS_PROMPT, "Придумай один случайный тезис для спора."
    )
    return str(data["thesis"])
