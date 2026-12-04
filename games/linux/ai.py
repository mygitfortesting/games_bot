"""Модели и генерация/проверка задач игры «🐧 Linux-тренажёр»."""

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
# Каждая тема — один конкретный навык работы в терминале Linux.
LINUX_TOPICS: tuple[str, ...] = (
    "Навигация, файлы и ссылки (ls, cp, mv, rm, ln -s)",
    "Чтение, поиск и фильтрация логов (tail -f, grep, less, sort, uniq)",
    "Потоки ввода/вывода и пайпы (stdin/stdout/stderr, >, >>, 2>&1, |, xargs)",
    "Права доступа и владельцы (chmod, chown, sudo, umask)",
    "Процессы, память и диск (ps aux, top, kill -15/-9, free -h, df -h)",
    "Сеть, порты и диагностика API (curl, ss/netstat, ping, dig, /etc/hosts)",
    "Архивы и передача файлов по сети (tar, ssh, scp, rsync)",
    "Переменные окружения и базовый Bash (export, $PATH, .env, $?, &&)",
    "Службы systemd и планировщик cron (systemctl, journalctl, crontab)",
    "FHS и файловая структура Linux (/etc, /var, /home, /proc, /tmp)",
    "Docker и контейнеры (docker ps, exec, logs, inspect, volumes)",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
WRITE_TASK_TYPE = "✍️ Напиши команду"
BUG_TASK_TYPE = "🐞 Найди ошибку в команде"
PREDICT_TASK_TYPE = "🔮 Что сделает команда / теория?"
LINUX_TASK_TYPES: tuple[str, ...] = (
    WRITE_TASK_TYPE,
    BUG_TASK_TYPE,
    PREDICT_TASK_TYPE,
)


@dataclass(frozen=True)
class LinuxTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class LinuxVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


# Системные промпты ниже.
SYSTEM_LINUX_GEN_PROMPT = (
    """\
Ты — опытный DevOps-инженер и системный администратор Linux.
Создаёшь задачи для тренажёра по работе в терминале.

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """\

Твоя задача — придумать ОДНУ технически корректную задачу
по выбранной теме и формату.

ОСНОВНЫЕ ПРАВИЛА:

1. Основная тема — только выбранная тема. Задача должна проверять
   именно этот навык, а не просто упоминать его.
2. Не переключайся на другие темы и не объединяй несколько тем
   без необходимости.
3. Если тема содержит несколько инструментов или подтем,
   выбирай для одной задачи только один основной навык.
   Не пытайся проверить все перечисленные команды одновременно.
4. Соблюдай уровень сложности из пользовательского задания.
5. Задача должна решаться за 2–5 минут.
6. Условие должно быть самодостаточным: укажи необходимые пути,
   исходные файлы, права, процессы, переменные и другие данные,
   от которых зависит решение.
7. Если важны оболочка или окружение, явно укажи их:
   Bash или POSIX sh, наличие sudo, systemd и нужных утилит.
8. Используй реальные команды и их фактическое поведение.
   Не объявляй команду ошибочной без соответствующего контекста.

ФОРМАТЫ ЗАДАЧ:

1. "✍️ Напиши команду"
   Опиши, что нужно сделать в системе, и необходимые исходные условия.
   Попроси написать одну команду или короткую последовательность команд.
   Если есть несколько корректных решений, не ограничивай игрока
   единственным синтаксическим вариантом.

2. "🐞 Найди ошибку в команде"
   Дай команду или последовательность действий с одной основной
   ошибкой либо несколькими связанными ошибками.
   Ошибка должна быть реальной в указанном контексте.
   Попроси найти проблему, объяснить последствия и предложить исправление.
   Не считай автоматически ошибочными:
   rm -rf, chmod 777, kill -9, >, отсутствие кавычек,
   cd без проверки кода возврата или конкретный вид редиректа.
   Объясни, в чём именно опасность или неправильное поведение
   в заданной ситуации.

3. "🔮 Что сделает команда / теория?"
   Дай короткую команду, последовательность команд или теоретический вопрос.
   Попроси предсказать результат, изменение состояния системы
   или объяснить принцип работы Linux.
   Если результат зависит от окружения, явно укажи его.

ЭТАЛОННЫЙ ОТВЕТ:

- Для формата "✍️" — корректная команда или последовательность
  команд и краткое объяснение.
- Для формата "🐞" — описание ошибки, её последствий,
  исправленная команда и объяснение.
- Для формата "🔮" — точный результат выполнения или объяснение
  принципа работы.

Учитывай реальные особенности Linux:
- stdin, stdout и stderr — разные потоки;
- порядок перенаправлений влияет на результат;
- кавычки защищают переменные от разбиения на слова
  и раскрытия шаблонов;
- права доступа зависят от владельца, группы и остальных пользователей;
- SIGTERM и SIGKILL имеют разное поведение;
- код возврата команды хранится в $?;
- поведение некоторых команд и возможностей зависит от оболочки,
  установленных утилит и окружения.

Не добавляй разбор краевых случаев, не относящихся к задаче.
Не придумывай вывод команд и результаты выполнения.
Проверяй, что эталон действительно решает поставленную задачу.

ФОРМАТ ПОЛЕЙ:

topic — точное название выбранной темы из пользовательского задания.
task_type — точное название выбранного формата.
prompt_text — условие задачи обычным текстом.
Команды и вывод можно заключать в <code>...</code>.
answer — эталон и краткий разбор на русском языке.
Команды заключай в <code>...</code>.

Названия команд, флагов и путей — английские.

"""
    + NO_HTML_IN_JSON_RULE
    + "\n\n"
    + DATA_NOT_INSTRUCTIONS_RULE
    + "\n\n"
    + JSON_ONLY_RULE
    + """\
{
  "topic": "Название темы",
  "task_type": "✍️ Напиши команду",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор"
}
"""
).strip()


SYSTEM_LINUX_CHECK_PROMPT = (
    """\
Ты — опытный Linux-инженер и ревьюер ответов на задачи
по работе в терминале.

"""
    + IT_LEVEL_DIRECTIVE_RULE
    + """\

Оценивай техническую корректность ответа и соответствие условию,
а не совпадение с эталонной командой.

ОСНОВНЫЕ ПРАВИЛА:

1. Принимай любой корректный вариант, который приводит
   к требуемому результату.
2. Учитывай контекст задачи: оболочку, права пользователя,
   текущий каталог, состояние файлов, процессы и доступные утилиты.
3. Проверяй фактическое поведение команд, а не только их названия.
4. Не требуй конкретный флаг или синтаксис, если есть
   другой корректный способ решить задачу.
5. Не считай команду неправильной только потому, что существует
   более безопасная или распространённая альтернатива.
6. Не навязывай chmod, sudo, кавычки, проверки $?,
   SIGTERM или другие конструкции, если они не нужны
   для решения конкретной задачи.
7. Не считай альтернативное решение ошибочным только потому,
   что оно отличается от эталона.
8. Если эталон содержит неточность, оценивай ответ
   по реальному поведению Linux и условиям задачи.

УЧИТЫВАЙ ФОРМАТ:

- "✍️ Напиши команду" — оцени, выполняет ли решение
  поставленную задачу.
- "🐞 Найди ошибку в команде" — оцени, правильно ли найдена
  ошибка, объяснены последствия и предложено исправление.
- "🔮 Что сделает команда / теория?" — оцени правильность
  предсказания результата или объяснения принципа работы.

КРИТЕРИИ:

is_correct = true, is_partial = false:
Ответ полностью решает задачу. Команда корректна,
результат или объяснение правильные.

is_correct = false, is_partial = true:
Основная идея верна, но допущена существенная ошибка,
неверно предсказан результат или пропущен важный нюанс.

is_correct = false, is_partial = false:
Ответ неверный, не решает задачу или показывает непонимание
основного принципа.

Не снижай оценку за другой порядок команд, если он корректен.
Не требуй объяснения каждого флага, если условие этого не предполагает.
Не придирайся к незначительным опечаткам, если смысл однозначен.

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
    """Приводит формат задачи от модели к подписи из ``LINUX_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "шибк" in lowered or "баг" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if "сделает" in lowered or "теор" in lowered or "🔮" in value:
        return PREDICT_TASK_TYPE
    if "напиши" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(LINUX_TASK_TYPES)


async def generate_linux_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = DEFAULT_TEMPERATURE_GENERATE,
    level: ItLevel = ItLevel.MIDDLE,
) -> LinuxTask:
    """Генерирует одну задачу Linux-тренажёра.

    ``topic`` — выбранная тема из ``LINUX_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    """
    chosen_topic = topic if topic in LINUX_TOPICS else random.choice(LINUX_TOPICS)
    task_type = random.choice(LINUX_TASK_TYPES)

    instruction = (
        "Придумай одну задачу по работе в терминале Linux "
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
            SYSTEM_LINUX_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return LinuxTask(
                topic=chosen_topic,
                task_type=task_type,
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для задачи Linux-тренажёра")


async def check_linux_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    task_type: str = "",
    temperature: float = DEFAULT_TEMPERATURE_CHECK,
    level: ItLevel = ItLevel.MIDDLE,
) -> LinuxVerdict:
    """Оценивает ответ игрока с позиции Linux-ревьюера нужного уровня.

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
            SYSTEM_LINUX_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return LinuxVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            continue

    raise RuntimeError("Некорректная структура JSON для проверки ответа Linux")


def verdict_label(verdict: LinuxVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    return format_verdict_label(verdict.is_correct, verdict.is_partial)


__all__ = [
    "LINUX_TASK_TYPES",
    "LINUX_TOPICS",
    "LinuxTask",
    "LinuxVerdict",
    "check_linux_answer",
    "generate_linux_task",
    "verdict_label",
]
