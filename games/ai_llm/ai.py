"""Модели и генерация/проверка задач игры «🤖 AI & LLM тренажёр»."""

import random
from dataclasses import dataclass

from games.common import ItLevel, build_level_hint
from services.ai_client import (
    ask_ai_json,
    build_exclusion_hint,
    parse_bool,
    pick_seed_word,
    user_pick_prompt,
)

# Темы тренажёра: название темы уходит в промпт и в закрепление темы в FSM.
# Каждая тема — один конкретный навык работы с AI/LLM-приложениями.
AI_LLM_TOPICS: tuple[str, ...] = (
    "Основы LLM (токены, контекстное окно, temperature, top_p, эмбеддинги)",
    "Промпт-инжиниринг и JSON-контракты (System/User, Few-shot, CoT)",
    "Архитектура RAG (чанкинг, векторный и гибридный поиск, реранкер)",
    "Тестирование недетерминированных AI-систем (Golden dataset, регрессия промптов)",
    "LLM-as-a-Judge и метрики оценки (Faithfulness, Relevance, DeepEval, Ragas)",
    "Галлюцинации, дрейф формата и отказоустойчивость (Fallback, ретраи)",
    "Безопасность AI-приложений (Prompt Injection, Jailbreak, защита данных)",
    "AI-агенты, Tool Use / Function Calling и протокол MCP",
    "Оптимизация контекста, скорости и стоимости (кэширование, сжатие истории)",
    "Применение AI в QA и разработке (генерация тест-кейсов, ревью, тестирование ботов)",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
INTERVIEW_TASK_TYPE = "❓ Вопрос с собеседования"
BUG_TASK_TYPE = "🐞 Найди проблему в AI-кейсе / промпте"
DESIGN_TASK_TYPE = "🛠 Спроектируй проверку AI-фичи"
AI_LLM_TASK_TYPES: tuple[str, ...] = (
    INTERVIEW_TASK_TYPE,
    BUG_TASK_TYPE,
    DESIGN_TASK_TYPE,
)


@dataclass(frozen=True)
class AiLlmTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class AiLlmVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


# Системные промпты ниже. Роль нейтральна к уровню («опытный AI QA /
# LLM-инженер»): планку сложности задаёт только ``build_level_hint(level)``.
SYSTEM_AI_LLM_GEN_PROMPT = """
Ты — опытный AI QA / LLM-инженер, который ведёт тренажёр по разработке
и тестированию AI/LLM-приложений.

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базовых понятий (токены, контекстное окно, простой промпт,
базовый вызов модели).

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "❓ вопрос с собеседования" — теоретический вопрос с практическим уклоном:
   чем отличаются temperature и top_p, что такое эмбеддинг, как устроен RAG,
   зачем нужен реранкер, как оценивать ответ LLM.
2. "🐞 найди проблему в AI-кейсе / промпте" — дан реальный кейс с КЛАССИЧЕСКОЙ
   ловушкой: промпт без явного JSON-контракта, отсутствие валидации формата,
   контекст переполнен и модель «забыла» инструкцию, RAG без реранкера отдаёт
   нерелевантные чанки, инъекция в тексте документа, отсутствие fallback и
   ретраев, недетерминированная проверка без Golden dataset.
3. "🛠 спроектируй проверку AI-фичи" — дан продукт или фича (чат-бот поддержки,
   генератор тест-кейсов, суммаризатор тикетов): предложить стратегию проверки —
   набор метрик, датасет, LLM-as-a-Judge и ручную валидацию, защиту от
   галлюцинаций и дрейфа формата.

Требования к задаче:
1. Условие самодостаточно: промпт, кейс или описание фичи даны в тексте,
   внешние данные о конкретном проекте не нужны.
2. Задача решается за 2–5 минут.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "❓ вопрос с собеседования",
   "🐞 найди проблему в AI-кейсе / промпте", "🛠 спроектируй проверку AI-фичи".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без
   markdown-обёрток: вводные данные, затем требование.
6. "answer" — эталон в HTML: примеры промптов и кода внутри тега <code>...</code>
   (для формата «🐞» — исправленный промпт и абзац «В чём проблема: ...»; для
   «🛠» — план проверки с метриками и датасетом), затем краткий разбор краевых
   случаев (недетерминизм, галлюцинации, стоимость, безопасность).
7. Язык объяснений: строго русский. Термины, метрики и код — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк (кроме <code> внутри "answer").

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "❓ вопрос с собеседования",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_AI_LLM_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный AI QA / LLM-инженер, который
ревьюит ответы игрока. Оцени ответ на задачу тренажёра строго по уровню
сложности, указанному в задании: не предъявляй к Junior требования более
высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по смыслу: принимается
   ЛЮБОЙ корректный вариант решения — другой промпт с тем же контрактом, другая
   метрика того же смысла, иной набор проверок, — если он решает задачу.
2. Отдельно проверь краевые случаи: валидация JSON-формата и ретраи/fallback,
   защита от Prompt Injection, работа с нерелевантными чанками RAG, метрики
   качества (Faithfulness, Relevance) и Golden dataset вместо «на глаз».
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае
   или не хватает важного шага проверки. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные
   мысли (конкретно), затем назови недостающий нюанс или ошибку и нужный приём.
   Не пересказывай эталон целиком.
6. Учти формат задачи: для «🛠» ответ — план проверки, для «🐞» — объяснение
   проблемы и исправление, а не обязательно готовый код.
7. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк.

Язык: строго русский.
Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "is_correct": false,
  "is_partial": false,
  "reply": "Обратная связь игроку"
}
""".strip()


def _normalize_task_type(value: str) -> str:
    """Приводит формат задачи от модели к подписи из ``AI_LLM_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "проблем" in lowered or "ошибк" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if "спроект" in lowered or "проверк" in lowered or "🛠" in value:
        return DESIGN_TASK_TYPE
    if "вопрос" in lowered or "❓" in value:
        return INTERVIEW_TASK_TYPE
    return random.choice(AI_LLM_TASK_TYPES)


async def generate_ai_llm_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = 0.9,
    level: ItLevel = ItLevel.MIDDLE,
) -> AiLlmTask:
    """Генерирует одну задачу AI & LLM тренажёра.

    ``topic`` — выбранная тема из ``AI_LLM_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    """
    chosen_topic = topic if topic in AI_LLM_TOPICS else random.choice(AI_LLM_TOPICS)
    task_type = random.choice(AI_LLM_TASK_TYPES)
    instruction = (
        "Придумай одну задачу по разработке и тестированию AI/LLM-приложений "
        f"в формате «{task_type}» по теме «{chosen_topic}».\n"
        f"{build_level_hint(level)}\n"
        "Остальные темы тренажёра (для контекста): "
        f"{'; '.join(AI_LLM_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_AI_LLM_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return AiLlmTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи AI & LLM тренажёра")


async def check_ai_llm_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> AiLlmVerdict:
    """Оценивает ответ игрока с позиции AI QA / LLM-инженера нужного уровня.

    ``level`` — уровень сложности: ревью и требования к краевым случаям
    соответствуют кандидату этого уровня.
    """
    user_prompt = (
        f"Условие задачи:\n{task_text}\n\n"
        f"Эталонный ответ:\n{reference_answer}\n\n"
        f"Ответ игрока:\n«{user_answer}»\n\n"
        f"{build_level_hint(level)}\n\n"
        "Оцени ответ строго по инструкции."
    )

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_AI_LLM_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return AiLlmVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа AI & LLM")


def verdict_label(verdict: AiLlmVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "AI_LLM_TASK_TYPES",
    "AI_LLM_TOPICS",
    "AiLlmTask",
    "AiLlmVerdict",
    "check_ai_llm_answer",
    "generate_ai_llm_task",
    "verdict_label",
]
