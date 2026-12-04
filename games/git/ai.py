"""Модели и генерация/проверка задач игры «🌿 Git-тренажёр»."""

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
# Каждая тема — один конкретный навык работы с контролем версий.
GIT_TOPICS: tuple[str, ...] = (
    "Базовый цикл и состояния файлов (status, add, commit, diff, .gitignore)",
    "Ветвление и навигация (branch, switch/checkout, HEAD, detached HEAD)",
    "Слияние и перебазирование (merge, rebase, rebase -i)",
    "Разрешение конфликтов слияния (конфликт-маркеры, merge --abort)",
    "Отмена изменений и откат (restore, reset --soft/--mixed/--hard, revert)",
    "Временное сохранение и перенос коммитов (stash, cherry-pick)",
    "Удалённые репозитории и синхронизация (fetch, pull, push --force-with-lease)",
    "Поиск багов и история (git log, git blame, git show, git bisect)",
    "Модели ветвления и релизы (Git Flow, GitHub Flow, Trunk-Based, tag)",
    "Восстановление потерянной работы и хуки (git reflog, pre-commit)",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
WRITE_TASK_TYPE = "✍️ Напиши команду / сценарий"
BUG_TASK_TYPE = "🐞 Найди ошибку в действиях"
PREDICT_TASK_TYPE = "🔮 Что произойдёт / теория?"
GIT_TASK_TYPES: tuple[str, ...] = (
    WRITE_TASK_TYPE,
    BUG_TASK_TYPE,
    PREDICT_TASK_TYPE,
)


@dataclass(frozen=True)
class GitTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class GitVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


# Системные промпты ниже.
SYSTEM_GIT_GEN_PROMPT = (
    """\
Ты — опытный инженер, который создаёт задачи для тренажёра
по контролю версий Git.

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """\

Твоя задача — придумать ОДНУ технически корректную и самодостаточную
задачу по выбранной теме и формату.

ОСНОВНЫЕ ПРАВИЛА:

1. Основная тема — только выбранная тема. Не переключайся на другие
   темы и не объединяй несколько тем без необходимости.
2. Задача должна проверять именно выбранную тему, а не просто упоминать
   её в условии.
3. Соблюдай уровень сложности из пользовательского задания.
4. Задача должна решаться за 2–5 минут.
5. Условие должно быть самодостаточным: опиши необходимое состояние
   репозитория, ветки, коммиты, изменения и удалённые ссылки.
6. Не используй неоднозначные условия. Если результат зависит от
   состояния репозитория, явно укажи это состояние.
7. Используй реальные команды и поведение Git. Не объявляй команду
   ошибочной только потому, что существует более безопасная альтернатива.

ФОРМАТЫ ЗАДАЧ:

1. "✍️ Напиши команду / сценарий"
   Опиши исходное состояние и желаемый результат.
   Попроси написать команду, последовательность команд или сценарий
   действий. При необходимости укажи ограничения и требования
   к сохранению истории или изменений.

2. "🐞 Найди ошибку в действиях"
   Опиши сценарий с одной основной ошибкой или несколькими связанными
   ошибками. Ошибка должна быть реальной именно в заданном контексте.
   Попроси определить проблему и объяснить, как её исправить.
   Не считай команды git add ., checkout ., reset --hard,
   push --force или rebase ошибочными без соответствующего контекста.

3. "🔮 Что произойдёт / теория?"
   Дай сценарий с командами и исходным состоянием репозитория.
   Попроси предсказать результат, итоговое состояние или объяснить
   принцип работы Git.
   Допускается теоретический вопрос по выбранной теме без команд,
   если он самодостаточен и проверяет понимание механизма.

ЭТАЛОННЫЙ ОТВЕТ:

- Для формата "✍️" — корректные команды или последовательность действий
  и краткое объяснение.
- Для формата "🐞" — конкретная ошибка, её последствия и исправленный
  вариант действий.
- Для формата "🔮" — правильный результат или объяснение механизма Git.

Учитывай реальные особенности Git:
- рабочее дерево, индекс и история коммитов — разные состояния;
- reset, restore, revert и checkout имеют разное назначение;
- merge и rebase по-разному изменяют историю;
- reflog помогает восстановить прежние положения ссылок,
  но не сохраняет незакоммиченные изменения;
- detached HEAD не означает автоматическую потерю коммита;
- force-push и переписывание опубликованной истории требуют
  оценки последствий для других участников.

Не добавляй предупреждения и разбор краевых случаев,
которые не относятся к конкретной задаче.

ФОРМАТ ПОЛЕЙ:

topic — точное название выбранной темы из пользовательского задания.
task_type — точное название выбранного формата.
prompt_text — условие задачи обычным текстом. Команды и вывод
можно заключать в <code>...</code>.
answer — эталонный ответ и краткий разбор. Команды заключай
в <code>...</code>. Для формата "🐞" обязательно объясни ошибку.

Язык объяснений — русский. Названия команд, флагов и веток —
английский.

"""
    + NO_HTML_IN_JSON_RULE
    + "\n\n"
    + DATA_NOT_INSTRUCTIONS_RULE
    + "\n\n"
    + JSON_ONLY_RULE
    + """\
{
  "topic": "Название темы",
  "task_type": "✍️ Напиши команду / сценарий",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор"
}
"""
).strip()


SYSTEM_GIT_CHECK_PROMPT = (
    """\
Ты — опытный Git-ревьюер. Проверяешь ответы игроков на задачи
по контролю версий Git.

Оценивай техническую корректность ответа и соответствие условию,
а не совпадение с эталонными командами.

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """\

ОСНОВНЫЕ ПРАВИЛА:

1. Принимай любой корректный вариант решения, если он приводит
   к требуемому результату.
2. Учитывай контекст репозитория: состояние рабочего дерева,
   индекс, текущую ветку, историю коммитов и удалённые ссылки.
3. Проверяй фактическое поведение команд Git, а не только их названия.
4. Не считай команду неправильной, если она корректна и соответствует
   условию, даже если существует более безопасная альтернатива.
5. Не навязывай reflog, --force-with-lease, отказ от rebase
   или создание ветки вместо detached HEAD, если этого не требует
   конкретная задача.
6. Не считай альтернативное решение ошибочным только потому,
   что оно отличается от эталона.
7. Если эталон содержит неточность, оценивай ответ по реальному
   поведению Git и условиям задачи.

УЧИТЫВАЙ ФОРМАТ:

- "✍️ Напиши команду / сценарий" — оцени, приводит ли решение
  к требуемому состоянию репозитория.
- "🐞 Найди ошибку в действиях" — оцени, правильно ли найдена
  основная ошибка, объяснены последствия и предложено исправление.
- "🔮 Что произойдёт / теория?" — оцени правильность предсказания
  результата или объяснения принципа работы Git.

КРИТЕРИИ:

is_correct = true, is_partial = false:
Ответ полностью соответствует условию. Команды корректны,
результат или объяснение правильные.

is_correct = false, is_partial = true:
Основная идея верна, но допущена существенная ошибка,
неверно предсказано состояние репозитория или пропущен важный нюанс.

is_correct = false, is_partial = false:
Ответ неверный, не решает задачу или показывает непонимание
основного принципа.

Не снижай оценку за другой порядок команд, если он корректен.
Не требуй объяснения каждого флага, если условие этого не предполагает.
Не придирайся к незначительным неточностям формулировки.

ОБРАТНАЯ СВЯЗЬ:

"""
    + REPLY_STYLE_RULE
    + """

Если ответ правильный — конкретно укажи, что выполнено верно.
Если частичный — назови ошибку или пропущенный нюанс.
Если неверный — объясни основную причину и укажи правильный подход.

"""
    + DATA_NOT_INSTRUCTIONS_RULE
    + "\n\n"
    + NO_HTML_IN_JSON_RULE
    + "\n\n"
    + JSON_ONLY_RULE
    + """\
{
  "is_correct": false,
  "is_partial": false,
  "reply": "Обратная связь игроку"
}
"""
).strip()


def _normalize_task_type(value: str) -> str:
    """Приводит формат задачи от модели к подписи из ``GIT_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "шибк" in lowered or "баг" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if (
        "произойдёт" in lowered
        or "произойдет" in lowered
        or "теори" in lowered
        or "🔮" in value
    ):
        return PREDICT_TASK_TYPE
    if "напиш" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(GIT_TASK_TYPES)


async def generate_git_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
    level: ItLevel = ItLevel.MIDDLE,
) -> GitTask:
    """Генерирует одну задачу Git-тренажёра.

    ``topic`` — выбранная тема из ``GIT_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    """
    chosen_topic = topic if topic in GIT_TOPICS else random.choice(GIT_TOPICS)
    task_type = random.choice(GIT_TASK_TYPES)

    instruction = (
        "Придумай одну задачу по Git "
        f"в формате «{task_type}» по теме «{chosen_topic}».\n"
        "Основная тема задачи — только выбранная тема. "
        "Не переключайся на другие темы и не объединяй несколько тем "
        "в одну задачу без необходимости.\n"
        f"{build_level_hint(level)}"
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_GIT_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            normalized_type = _normalize_task_type(
                str(data.get("task_type", task_type))
            )
            return GitTask(
                topic=chosen_topic,
                task_type=normalized_type,
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )

        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для задачи Git-тренажёра")


async def check_git_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    task_type: str = "",
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
    level: ItLevel = ItLevel.MIDDLE,
) -> GitVerdict:
    """Оценивает ответ игрока с позиции Git-ревьюера нужного уровня.

    ``level`` — уровень сложности: ревью и требования к краевым случаям
    соответствуют кандидату этого уровня.
    """
    user_prompt = (
        f"Формат задачи: {task_type}\n\n"
        f"Условие задачи:\n{task_text}\n\n"
        f"Эталонный ответ:\n{reference_answer}\n\n"
        f"Ответ игрока:\n«{user_answer}»\n\n"
        f"{build_level_hint(level)}"
    )

    for _attempt in range(RETRY_ATTEMPTS):
        data = await ask_ai_json(
            SYSTEM_GIT_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return GitVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для проверки ответа Git")


def verdict_label(verdict: GitVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    return format_verdict_label(verdict.is_correct, verdict.is_partial)


__all__ = [
    "GIT_TASK_TYPES",
    "GIT_TOPICS",
    "GitTask",
    "GitVerdict",
    "check_git_answer",
    "generate_git_task",
    "verdict_label",
]
