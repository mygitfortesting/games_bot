import json
import os
from dataclasses import dataclass

from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv()


@dataclass(frozen=True)
class EchoRound:
    phrases: list[str]  # 4 реплики одного персонажа
    options: list[str]  # 4 варианта психологического механизма
    correct_index: int  # индекс правильного ответа (0..3)
    explanation: str  # разбор после выбора игрока


SYSTEM_PROMPT = """
Ты — супервизор и мастер провокативной психологии (школа Фрэнка Фарелли).
Сгенерируй сложный, тонкий раунд для игры «Эхо — найди повторяющийся механизм».

Задача:
1. Выбери один глубинный психологический механизм или скрытую вторичную выгоду
   (например: контроль через беспомощность, страх близости под видом занятости,
   избегание ответственности через жертвенность, запрет на успех/радость,
   торг с реальностью, обесценивание как защита от зависти, скрытая агрессия
   под видом заботы, страх проявленности, перфекционизм как способ не начинать и другие).
2. Придумай одного живого персонажа и 4 его реплики из РАЗНЫХ сфер жизни
   (работа, дружба, семья, быт, хобби и другие), в которых работает этот ОДИН механизм.

Критически важные правила усложнения:
- ЗАПРЕЩЕНО использовать слова-подсказки в лоб (не пиши «я должен», «я боюсь»,
  «мне стыдно», «я перфекционист», «чувствую вину», если это и есть ответ).
- Персонаж должен звучать убедительно, рационально и «по-взрослому» —
  маскировать защиту под логику, заботу о других, обстоятельства или здравый смысл.
- Все 4 варианта в "options" должны быть психологически грамотными и близкими
  по смыслу (никаких абсурдных вариантов):
  * один вариант (correct_index) — точное попадание в корень механизма;
  * остальные три — смежные механизмы, которые подходят лишь к 1–2 фразам,
    но не объясняют все 4 сразу.
- Перемешивай позицию правильного ответа (correct_index от 0 до 3).
- Язык: русский.

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "phrases": ["реплика 1", "реплика 2", "реплика 3", "реплика 4"],
  "options": ["вариант 1", "вариант 2", "вариант 3", "вариант 4"],
  "correct_index": 0,
  "explanation": "Разбор: какой общий стержень объединяет все 4 реплики и почему 
  остальные варианты не подходят ко всем ситуациям сразу."
}
""".strip()


async def generate_echo_round() -> EchoRound:
    """Запрашивает у OpenRouter новый раунд игры «Эхо»."""
    client = AsyncOpenAI(
        api_key=os.getenv("AI_API_KEY", ""),
        base_url=os.getenv("AI_BASE_URL", ""),
    )
    model = os.getenv("AI_MODEL", "")

    for attempt in range(2):
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Сгенерируй новый уникальный кейс."},
            ],
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content or "{}"
        start = raw.find("{")
        end = raw.rfind("}")
        cleaned = raw[start : end + 1] if start != -1 and end != -1 else raw

        try:
            data = json.loads(cleaned, strict=False)
            return EchoRound(
                phrases=data["phrases"],
                options=data["options"],
                correct_index=int(data["correct_index"]),
                explanation=data["explanation"],
            )
        except (json.JSONDecodeError, KeyError, ValueError):
            if attempt == 1:
                raise

    raise RuntimeError("Не удалось получить корректный JSON от модели")
