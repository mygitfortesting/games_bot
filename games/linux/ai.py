"""Модели и генерация/проверка задач игры «🐧 Linux-тренажёр»."""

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
    "Устройство Linux и контейнеры (FHS /etc /var/log /proc, логи в Docker)",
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
SYSTEM_LINUX_GEN_PROMPT = """
Ты — опытный DevOps-инженер и системный администратор Linux, который ведёт
тренажёр по работе в терминале.

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базовых команд и типовых сценариев.

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "✍️ напиши команду" — дано ТЗ обычным текстом (что нужно сделать в системе,
   какая структура файлов или что видно в выводе): написать команду или короткую
   цепочку команд.
2. "🐞 найди ошибку в команде" — дана команда с КЛАССИЧЕСКОЙ ловушкой: неверный
   порядок редиректов (2>&1 после пайпа), rm -rf без проверки пути, chmod 777
   вместо точечных прав, `>` вместо `>>` и потеря файла, grep без нужного флага,
   kill -9 до -15, `cd` без проверки кода возврата, кавычки вокруг переменных.
3. "🔮 что сделает команда / теория?" — дана короткая команда или вопрос по
   теории с неочевидным результатом: поведение пайпа и stderr, права после
   umask, что окажется в /var/log, чем отличается SIGTERM от SIGKILL, что
   вернёт `$?`, что покажет journalctl -f.

Требования к задаче:
1. Условие самодостаточно: дистрибутив не важен, пользователь обычный или
   через sudo, структура каталогов и вывод команд даны в тексте.
2. Задача решается за 2–5 минут, без внешних знаний о конкретном сервере.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "✍️ напиши команду",
   "🐞 найди ошибку в команде", "🔮 что сделает команда / теория?".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без
   markdown-обёрток: вводные данные, затем требование.
6. "answer" — эталон в HTML: команды внутри тега <code>...</code> (для формата
   «🐞» — исправленная команда и абзац «В чём ошибка: ...»; для «🔮» — что
   произойдёт и почему), затем краткий разбор краевых случаев (права, редиректы,
   портативность между bash и sh).
7. Язык объяснений: строго русский. Флаги, команды и пути — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк (кроме <code> внутри "answer").

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "✍️ напиши команду",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_LINUX_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный Linux-ревьюер ответов по работе
в терминале. Оцени ответ игрока на задачу тренажёра строго по уровню сложности,
указанному в задании: не предъявляй к Junior требования более высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по смыслу: принимается
   ЛЮБОЙ корректный вариант — другой флаг (`ls -l` или `stat`, `ss` или `netstat`,
   `systemctl status` или `journalctl -u`), — если команда решает ту же задачу.
2. Отдельно проверь краевые случаи: порядок и вид перенаправлений (2>&1, `>>`),
   кавычки вокруг переменных, права вместо chmod 777, корректная сигнал-команда,
   отсутствие разрушительных команд без проверки пути.
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае
   или неверный флаг. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные
   мысли (конкретно), затем назови недостающий нюанс или ошибку и нужную команду
   или флаг. Не пересказывай эталон целиком.
6. Учти формат задачи: для «🔮» ответ — объяснение результата, для «🐞» —
   объяснение ошибки, а не обязательно готовая команда.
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
    temperature: float = 0.9,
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
        f"{build_level_hint(level)}\n"
        "Остальные темы тренажёра (для контекста): "
        f"{'; '.join(LINUX_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_LINUX_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return LinuxTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи Linux-тренажёра")


async def check_linux_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> LinuxVerdict:
    """Оценивает ответ игрока с позиции Linux-ревьюера нужного уровня.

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
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа Linux")


def verdict_label(verdict: LinuxVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "LINUX_TASK_TYPES",
    "LINUX_TOPICS",
    "LinuxTask",
    "LinuxVerdict",
    "check_linux_answer",
    "generate_linux_task",
    "verdict_label",
]
