"""Модели и генерация/проверка задач игры «🌿 Git-тренажёр»."""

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
SYSTEM_GIT_GEN_PROMPT = """
Ты — опытный инженер, который ведёт тренажёр по контролю версий Git.

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базового цикла status / add / commit и простых веток.

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "✍️ напиши команду / сценарий" — дано ТЗ обычным текстом (какое состояние
   репозитория и что нужно получить): написать команду, короткую цепочку команд
   или сценарий шагов.
2. "🐞 найди ошибку в действиях" — дан сценарий с КЛАССИЧЕСКОЙ ловушкой:
   `pull` с несохранёнными изменениями, `push --force` вместо --force-with-lease,
   `reset --hard` до проверки reflog, rebase публичной ветки, коммит в detached
   HEAD, `git add .` вместо точечных файлов, конфликт-маркеры закоммичены,
   `checkout .` вместо `restore`.
3. "🔮 что произойдёт / теория?" — дан короткий сценарий с неочевидным
   результатом или вопрос по теории: что окажется в detached HEAD, чем
   отличается reset --soft от --mixed и --hard, куда попадут изменения после
   merge --abort, как восстановить коммит через reflog, что видит pre-commit.

Требования к задаче:
1. Условие самодостаточно: состояние репозитория (ветка, коммиты, изменения)
   дано в тексте, внешние данные о конкретном проекте не нужны.
2. Задача решается за 2–5 минут.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "✍️ напиши команду / сценарий",
   "🐞 найди ошибку в действиях", "🔮 что произойдёт / теория?".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без
   markdown-обёрток: вводные данные, затем требование.
6. "answer" — эталон в HTML: команды внутри тега <code>...</code> (для формата
   «🐞» — исправленные действия и абзац «В чём ошибка: ...»; для «🔮» — что
   произойдёт и почему), затем краткий разбор краевых случаев (переписывание
   истории, работа с чужими ветками, потеря изменений).
7. Язык объяснений: строго русский. Команды, флаги и имена веток — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк (кроме <code> внутри "answer").

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "✍️ напиши команду / сценарий",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_GIT_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный Git-ревьюер ответов игрока.
Оцени ответ на задачу тренажёра строго по уровню сложности, указанному в
задании: не предъявляй к Junior требования более высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по смыслу: принимается
   ЛЮБОЙ корректный вариант — `switch` или `checkout -b`, `restore` или
   `checkout -- <file>`, `reset --soft` + новый коммит или `commit --amend`, —
   если итоговое состояние репозитория совпадает.
2. Отдельно проверь краевые случаи: безопасность отмены (reflog до reset
   --hard), `--force-with-lease` вместо `--force`, отсутствие rebase и force-push
   в публичную ветку, пойманные конфликт-маркеры, ветка вместо detached HEAD.
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае
   или неверный флаг/порядок действий. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные
   мысли (конкретно), затем назови недостающий нюанс или ошибку и нужную
   команду Git. Не пересказывай эталон целиком.
6. Учти формат задачи: для «🔮» ответ — объяснение результата, для «🐞» —
   объяснение ошибки, а не обязательно готовый сценарий.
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
    """Приводит формат задачи от модели к подписи из ``GIT_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "шибк" in lowered or "баг" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if "произойдёт" in lowered or "произойдет" in lowered or "🔮" in value:
        return PREDICT_TASK_TYPE
    if "напиш" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(GIT_TASK_TYPES)


async def generate_git_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = 0.9,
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
        f"{build_level_hint(level)}\n"
        "Остальные темы тренажёра (для контекста): "
        f"{'; '.join(GIT_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_GIT_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return GitTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи Git-тренажёра")


async def check_git_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> GitVerdict:
    """Оценивает ответ игрока с позиции Git-ревьюера нужного уровня.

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
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа Git")


def verdict_label(verdict: GitVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "GIT_TASK_TYPES",
    "GIT_TOPICS",
    "GitTask",
    "GitVerdict",
    "check_git_answer",
    "generate_git_task",
    "verdict_label",
]
