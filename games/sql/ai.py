"""Модели и генерация/проверка задач игры «🗄 SQL-тренажёр» (PostgreSQL)."""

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
# Каждая тема — один конкретный навык с собеседования по PostgreSQL.
SQL_TOPICS: tuple[str, ...] = (
    "Проектирование таблиц и ограничения (DDL: PK, FK, UNIQUE, CHECK, CASCADE)",
    "Изменение данных (DML: INSERT, UPDATE, DELETE, RETURNING, ON CONFLICT)",
    "Виды JOIN и соединение таблиц (INNER, LEFT, FULL, SELF JOIN)",
    "Группировка и агрегации (GROUP BY, HAVING, COUNT(col), FILTER)",
    "Подзапросы и EXISTS (IN, NOT IN с NULL, EXISTS, коррелированные подзапросы)",
    "CTE и табличные выражения (WITH, цепочки CTE, WITH RECURSIVE)",
    "Оконные функции ранжирования и смещения (ROW_NUMBER, RANK, LAG, LEAD)",
    "Оконные агрегаты и рамки окна (PARTITION BY, ROWS BETWEEN)",
    "Ловушки NULL и типы данных PostgreSQL (COALESCE, NULLIF, CAST, JSONB)",
    "Индексы, EXPLAIN ANALYZE и транзакции (B-Tree, уровни изоляции)",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
WRITE_TASK_TYPE = "✍️ Напиши запрос"
BUG_TASK_TYPE = "🐞 Найди баг в запросе"
PREDICT_TASK_TYPE = "🔮 Что вернёт / сделает запрос?"
SQL_TASK_TYPES: tuple[str, ...] = (
    WRITE_TASK_TYPE,
    BUG_TASK_TYPE,
    PREDICT_TASK_TYPE,
)


@dataclass(frozen=True)
class SqlTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class SqlVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


SYSTEM_SQL_GEN_PROMPT = """
Ты — опытный Backend-разработчик и QA-инженер, который ведёт тренажёр по SQL.
Диалект строго PostgreSQL (никаких MySQL, SQL Server и Oracle-специфики).

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базового синтаксиса и типовых сценариев.

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "✍️ напиши" — дана компактная схема из 1–3 таблиц (DDL-строки) и бизнес-условие: написать SELECT-запрос, либо DDL/DML-операцию (создать/изменить таблицу, вставить/обновить/удалить строки) с ограничениями.
2. "🐞 найди баг" — дан небольшой PostgreSQL-запрос с КЛАССИЧЕСКОЙ ловушкой: WHERE вместо условия в LEFT JOIN, COUNT(*) там, где NULL должен отсекаться, потеря строк из-за NULL в сравнении, сломанный ON, нарушение внешнего ключа или каскада, GROUP BY без агрегата и т.п.
3. "🔮 что вернёт" — дан короткий запрос или операция DDL/DML с неочевидным результатом (затрагивает NULL, дубликаты, порядок, откат, ограничения).

Требования к задаче:
1. Условие самодостаточно: все нужные таблицы с колонками и типами, пары строк-данных и бизнес-смысл даны в тексте.
2. Задача решается за 2–5 минут, без внешних знаний о конкретной предметной области.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "✍️ напиши", "🐞 найди баг", "🔮 что вернёт".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без markdown-обёрток: схема таблиц и/или сам запрос, затем требование.
6. "answer" — эталон в HTML: SQL на PostgreSQL внутри тега <code>...</code> (для формата «🐞» — исправленный запрос и абзац «В чём баг: ...»; для «🔮» — ожидаемый результат и почему), затем краткий разбор краевых случаев: NULL, дубликаты, ограничения, индексы.
7. Язык объяснений: строго русский. Ключевые слова SQL — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON — форматируй абзацы только обычными переносами строк (кроме разрешённых в п. 6 тегов <code>).

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "✍️ напиши",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_SQL_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный QA / Backend-ревьюер SQL-ответов.
Оцени ответ игрока на задачу тренажёра по PostgreSQL строго по уровню сложности,
указанному в задании: не предъявляй к Junior требования более высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по результату: принимается ЛЮБОЙ корректный PostgreSQL-запрос — через CTE (WITH), подзапрос, JOIN или оконную функцию, — если он возвращает/делает то же самое.
2. Отдельно проверь краевые случаи: обработку NULL (IS NULL, COALESCE, NULLS LAST), дубликаты (DISTINCT, GROUP BY), порядок и ограничения (PK, FK, NOT NULL, UNIQUE, ON DELETE CASCADE/RESTRICT), корректный тип (CAST, ::numeric), а также что запрос синтаксически валиден для PostgreSQL.
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае или неверная конструкция. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные мысли (конкретно), затем назови недостающий нюанс или ошибку и нужную конструкцию PostgreSQL. Не пересказывай эталон целиком.
6. Учти, что это формат «🔮 что вернёт» или «🐞 найди баг»: там ответ — объяснение результата/ошибки, а не обязательно запрос.
7. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON — форматируй абзацы только обычными переносами строк.

Язык: строго русский.
Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "is_correct": false,
  "is_partial": false,
  "reply": "Обратная связь игроку"
}
""".strip()


def _normalize_task_type(value: str) -> str:
    """Приводит формат задачи от модели к одной из трёх подписей ``SQL_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "баг" in lowered:
        return BUG_TASK_TYPE
    if "что" in lowered or "верн" in lowered or "🔮" in value:
        return PREDICT_TASK_TYPE
    if "напиш" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(SQL_TASK_TYPES)


async def generate_sql_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = 0.9,
    level: ItLevel = ItLevel.MIDDLE,
) -> SqlTask:
    """Генерирует одну задачу SQL-тренажёра на PostgreSQL.

    ``topic`` — выбранная тема из ``SQL_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    """
    chosen_topic = topic if topic in SQL_TOPICS else random.choice(SQL_TOPICS)
    task_type = random.choice(SQL_TASK_TYPES)
    instruction = (
        "Придумай одну задачу по PostgreSQL "
        f"в формате «{task_type}» по теме «{chosen_topic}».\n"
        f"{build_level_hint(level)}\n"
        f"Остальные темы тренажёра (для контекста): {'; '.join(SQL_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_SQL_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return SqlTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи SQL-тренажёра")


async def check_sql_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> SqlVerdict:
    """Оценивает ответ игрока с позиции QA / Backend-ревьюера нужного уровня.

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
            SYSTEM_SQL_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return SqlVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа SQL")


def verdict_label(verdict: SqlVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "SQL_TASK_TYPES",
    "SQL_TOPICS",
    "SqlTask",
    "SqlVerdict",
    "check_sql_answer",
    "generate_sql_task",
    "verdict_label",
]
