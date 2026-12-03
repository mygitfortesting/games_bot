"""Модели и генерация/проверка задач игры «🐍 Python-тренажёр»."""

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
# Каждая тема — один конкретный навык с собеседования по Python.
PYTHON_TOPICS: tuple[str, ...] = (
    "Списки, кортежи, множества и словари (list, tuple, set, dict)",
    "Срезы, распаковка (*args/**kwargs) и comprehensions",
    "Ссылки, копирование и изменяемые аргументы по умолчанию",
    "Области видимости (LEGB) и замыкания (closure, late binding)",
    "Декораторы и функции высшего порядка (@wraps, zip, enumerate)",
    "Итераторы, генераторы и ключевое слово yield",
    "Контекстные менеджеры (with, @contextmanager) и pathlib",
    "ООП, @dataclass и базовые dunder-методы",
    "Исключения (try/except/else/finally) и строгая типизация",
    "Асинхронность (asyncio, gather) и тестирование на Pytest",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
WRITE_TASK_TYPE = "✍️ Напиши код"
BUG_TASK_TYPE = "🐞 Найди баг в коде"
PREDICT_TASK_TYPE = "🔮 Что выведет / сделает код?"
PYTHON_TASK_TYPES: tuple[str, ...] = (
    WRITE_TASK_TYPE,
    BUG_TASK_TYPE,
    PREDICT_TASK_TYPE,
)


@dataclass(frozen=True)
class PythonTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class PythonVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


# Системные промпты ниже.
SYSTEM_PYTHON_GEN_PROMPT = """
Ты — опытный Python-разработчик и QA-инженер, который ведёт тренажёр по Python.
Версия языка строго Python 3.12+, стандартная библиотека, без сторонних фреймворков.

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базового синтаксиса и типовых сценариев.

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "✍️ напиши" — дано ТЗ обычным текстом (сигнатура функции, ожидаемое поведение,
   примеры вход/выход): написать функцию или небольшой класс на Python.
2. "🐞 найди баг" — дан небольшой листинг с КЛАССИЧЕСКОЙ ловушкой: изменяемый
   аргумент по умолчанию, позднее связывание в замыкании, мутация списка при
   итерации, изменение списка через псевдоним, изменение коллекции во время
   обхода, `is` вместо `==`, забытый `await`, блокирующий вызов внутри корутины,
   неправильный порядок аргументов и т.п.
3. "🔮 что выведет" — дан короткий листинг с неочевидным результатом (затрагивает
   изменяемые объекты, срезы, порядок вычислений, замыкания, exceptions, asyncio).

Требования к задаче:
1. Условие самодостаточно: всё нужное — импорты, данные, ожидаемое поведение —
   дано в тексте.
2. Задача решается за 2–5 минут, без внешних знаний о конкретной предметной области.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "✍️ напиши", "🐞 найди баг",
   "🔮 что выведет".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без
   markdown-обёрток: листинг кода, затем требование.
6. "answer" — эталон в HTML: листинг кода внутри тега <code>...</code> (для формата
   «🐞» — исправленный код и абзац «В чём баг: ...»; для «🔮» — ожидаемый вывод и
   почему), затем краткий разбор краевых случаев и подводных камней.
7. Язык объяснений: строго русский. Ключевые слова Python — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк (кроме <code> внутри "answer").

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "✍️ напиши",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_PYTHON_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный Python-ревьюер ответов QA-инженера.
Оцени ответ игрока на задачу тренажёра по Python 3.12+ строго по уровню сложности,
указанному в задании: не предъявляй к Junior требования более высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по поведению: принимается
   ЛЮБОЙ корректный вариант кода — comprehension вместо цикла, другой порядок
   проверок, другой способ обхода, — если он даёт тот же результат.
2. Отдельно проверь краевые случаи: изменяемые аргументы по умолчанию, пустые
   коллекции, None, срезы и границы, изменяемый vs неизменяемый объект, ленивые
   генераторы, порядок исключений, корректность async/await и что код
   синтаксически валиден для Python 3.12.
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае или
   неверная конструкция. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные
   мысли (конкретно), затем назови недостающий нюанс или ошибку и нужную
   конструкцию Python. Не пересказывай эталон целиком.
6. Учти формат задачи: для «🔮 что выведет» ответ — объяснение результата, для
   «🐞 найди баг» — объяснение ошибки, а не обязательно готовый код.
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
    """Приводит формат задачи от модели к одной из подписей ``PYTHON_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "баг" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if "что" in lowered or "вывед" in lowered or "🔮" in value:
        return PREDICT_TASK_TYPE
    if "напиш" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(PYTHON_TASK_TYPES)


async def generate_python_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = 0.9,
    level: ItLevel = ItLevel.MIDDLE,
) -> PythonTask:
    """Генерирует одну задачу Python-тренажёра.

    ``topic`` — выбранная тема из ``PYTHON_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    Промпт длинный, но содержательный: список тем — только для контекста.
    """
    chosen_topic = topic if topic in PYTHON_TOPICS else random.choice(PYTHON_TOPICS)
    task_type = random.choice(PYTHON_TASK_TYPES)
    instruction = (
        "Придумай одну задачу по Python "
        f"в формате «{task_type}» по теме «{chosen_topic}».\n"
        f"{build_level_hint(level)}\n"
        f"Остальные темы тренажёра (для контекста): {'; '.join(PYTHON_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_PYTHON_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return PythonTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи Python-тренажёра")


async def check_python_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> PythonVerdict:
    """Оценивает ответ игрока с позиции Python-ревьюера нужного уровня.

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
            SYSTEM_PYTHON_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return PythonVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа Python")


def verdict_label(verdict: PythonVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "PYTHON_TASK_TYPES",
    "PYTHON_TOPICS",
    "PythonTask",
    "PythonVerdict",
    "check_python_answer",
    "generate_python_task",
    "verdict_label",
]
