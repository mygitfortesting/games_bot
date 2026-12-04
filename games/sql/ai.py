"""Модели и генерация/проверка задач игры «🗄 SQL-тренажёр» (PostgreSQL)."""

import random
from dataclasses import dataclass

from games.common import (
    IT_LEVEL_DIRECTIVE_RULE,
    RETRY_ATTEMPTS,
    ItLevel,
    build_level_hint,
    format_verdict_label,
)
from services.ai_client import (
    DATA_NOT_INSTRUCTIONS_RULE,
    DEFAULT_TEMPERATURE_CHECK,
    DEFAULT_TEMPERATURE_GENERATE,
    JSON_ONLY_RULE,
    NO_HTML_IN_JSON_RULE,
    REPLY_STYLE_RULE,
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


SYSTEM_SQL_GEN_PROMPT = (
    """\
Ты — опытный Backend-разработчик и QA-инженер.
Создаёшь задачи для тренажёра по SQL. Диалект — строго PostgreSQL.

Твоя задача — придумать ОДНУ технически корректную задачу
по выбранной теме и формату.

ОСНОВНЫЕ ПРАВИЛА:

- Основная тема — только выбранная тема. Не переключайся на другие
  темы и не объединяй несколько тем без необходимости.
- Соблюдай уровень сложности из пользовательского задания.
- Задача должна быть самодостаточной и решаться за 2–5 минут.
- Если для решения нужны данные, обязательно приведи схему таблиц,
  типы колонок и достаточное количество исходных строк.
- Не используй неоднозначные условия и недетерминированные результаты.
- Не требуй знаний диалектов MySQL, Oracle или SQL Server.
- Перед выдачей проверь синтаксис PostgreSQL и логическую корректность
  условия, запроса и эталонного результата.

УРОВНИ:

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """

ФОРМАТЫ ЗАДАЧ:

1. «✍️ Напиши запрос»:
   Дай схему таблиц и бизнес-условие.
   Попроси написать SQL-запрос или операцию DDL/DML.
   Укажи ожидаемый результат и дополнительные ограничения,
   если они необходимы для однозначного решения.

2. «🐞 Найди баг в запросе»:
   Дай схему, условие и запрос с одной основной ошибкой
   или несколькими связанными ошибками.
   Ошибка должна быть реальной: неправильный JOIN, фильтрация,
   обработка NULL, агрегация, подзапрос, ограничение и т. п.
   Попроси найти ошибку и объяснить, как её исправить.

3. «🔮 Что вернёт / сделает запрос?»:
   Дай схему, исходные данные и SQL-запрос.
   Попроси определить результат SELECT или последствия DDL/DML.
   Если результат зависит от порядка строк, обязательно укажи ORDER BY.
   Если важны транзакции или ограничения, опиши необходимые условия.

ЭТАЛОННЫЙ ОТВЕТ:

- Для «✍️ Напиши запрос» — корректный SQL и краткое объяснение.
- Для «🐞 Найди баг» — описание ошибки, исправленный SQL
  и объяснение последствий.
- Для «🔮 Что вернёт / сделает запрос?» — точный результат
  или изменение данных и объяснение почему.

Учитывай реальные особенности PostgreSQL:
NULL, трёхзначную логику, дубликаты, типы данных,
поведение JOIN, ограничения, транзакции и порядок строк.

Не объявляй конструкцию ошибочной, если она корректна
и соответствует условию. Например, COUNT(*) сам по себе
не является ошибкой при LEFT JOIN — всё зависит от того,
что именно требуется посчитать.

ФОРМАТ JSON:

topic — точное название выбранной темы из пользовательского задания.
task_type — точное название выбранного формата.
prompt_text — условие задачи обычным текстом: вводные данные и требование.
Схему таблиц и SQL-код можно оформлять в тег <code>...</code>.
answer — эталон и объяснение на русском языке; SQL-код — в тег <code>...</code>.
Язык объяснений: строго русский. Ключевые слова SQL — английские.

"""
    + NO_HTML_IN_JSON_RULE
    + """

Не придумывай результаты выполнения запроса.
Проверяй эталон на соответствие исходным данным и условию.

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """

{
  "topic": "Название темы",
  "task_type": "✍️ Напиши запрос",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор"
}
"""
).strip()


SYSTEM_SQL_CHECK_PROMPT = (
    """\
Ты — опытный Backend-разработчик и QA-инженер.
Проверяешь ответы на задачи по PostgreSQL.

Оценивай техническую корректность и соответствие условию,
а не совпадение с эталонным SQL.

ОСНОВНЫЕ ПРАВИЛА:

1. Принимай любой корректный PostgreSQL-запрос,
   который обеспечивает требуемый результат.
   Допустимы альтернативные решения через JOIN, CTE, подзапросы,
   EXISTS, оконные функции и другие подходящие конструкции.

2. Проверяй не только общий замысел, но и поведение запроса:
   - NULL и трёхзначную логику;
   - дубликаты и особенности DISTINCT;
   - JOIN и условия фильтрации;
   - GROUP BY и агрегатные функции;
   - типы данных и преобразования;
   - ограничения таблиц и последствия DDL/DML;
   - корректность транзакций, если они относятся к задаче.

3. Не требуй ORDER BY, если порядок строк не задан условием.
   Не считай разные допустимые варианты сортировки ошибкой,
   если порядок не влияет на требуемый результат.

4. Не считай запрос неправильным только из-за отличия
   от эталонной реализации. Проверяй его фактическую семантику.

5. Если в эталоне есть неточность, не используй её
   как основание для отклонения технически правильного ответа.

6. Учитывай выбранный формат:
   - «✍️ Напиши запрос» — оцени корректность SQL и результата.
   - «🐞 Найди баг» — оцени правильность найденной ошибки,
     объяснение её последствий и предложенное исправление.
   - «🔮 Что вернёт / сделает запрос?» — оцени предсказанный
     результат или изменение данных и объяснение.

УРОВЕНЬ:

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """

КРИТЕРИИ:

is_correct = true, is_partial = false:
Ответ полностью решает задачу. Запрос корректен, результат верен
или объяснение правильно раскрывает поведение SQL.

is_correct = false, is_partial = true:
Основная идея верна, но есть существенная ошибка,
неверный результат или пропущен важный нюанс.

is_correct = false, is_partial = false:
Решение неверное, не относится к задаче или показывает
непонимание основного принципа.

Не снижай оценку за небольшие опечатки, если смысл запроса
однозначно понятен и они не влияют на его корректность.
Но не засчитывай синтаксически или логически неверный SQL.

ОБРАТНАЯ СВЯЗЬ:

"""
    + REPLY_STYLE_RULE
    + """

Если ответ правильный — отметь, что именно выполнено верно.
Если частично правильный — укажи конкретную ошибку или пропуск.
Если неверный — объясни основную причину и назови нужную конструкцию.

Не придирайся к стилю написания SQL.
Не засчитывай ответ только за правильные термины.

БЕЗОПАСНОСТЬ:

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + """

ФОРМАТ ОТВЕТА:

"""
    + NO_HTML_IN_JSON_RULE
    + """

"""
    + JSON_ONLY_RULE
    + """

{
  "is_correct": false,
  "is_partial": false,
  "reply": "Обратная связь игроку"
}
"""
).strip()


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
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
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
        f"{build_level_hint(level)}"
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_SQL_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return SqlTask(
                topic=chosen_topic,
                task_type=task_type,
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для задачи SQL-тренажёра")


async def check_sql_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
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
        f"{build_level_hint(level)}"
    )

    for _attempt in range(RETRY_ATTEMPTS):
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
            continue

    raise RuntimeError("Некорректная структура JSON для проверки ответа SQL")


def verdict_label(verdict: SqlVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    return format_verdict_label(verdict.is_correct, verdict.is_partial)


__all__ = [
    "SQL_TASK_TYPES",
    "SQL_TOPICS",
    "SqlTask",
    "SqlVerdict",
    "check_sql_answer",
    "generate_sql_task",
    "verdict_label",
]
