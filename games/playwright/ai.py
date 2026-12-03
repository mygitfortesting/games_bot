"""Модели и генерация/проверка задач игры «🎭 Playwright-тренажёр»."""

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
# Каждая тема — один конкретный навык с собеседования по UI-автотестам.
PLAYWRIGHT_TOPICS: tuple[str, ...] = (
    "Локаторы и strict mode (get_by_role, get_by_test_id, get_by_label)",
    "Фильтрация и цепочки локаторов (.filter, .locator, списки элементов)",
    "Автоожидания (auto-waiting) и веб-ассерты expect",
    "Борьба с нестабильными тестами (flakiness, гонки состояний, анимации)",
    "Мокирование сети (page.route, route.fulfill, route.abort)",
    "Ожидание и проверка сетевых запросов (expect_response, expect_request)",
    "Page Object Model (POM) и Page Component",
    "Фикстуры pytest-playwright и изоляция BrowserContext",
    "Авторизация (storage_state), iframe, вкладки и работа с файлами",
    "Гибридные тесты API + UI (APIRequestContext), Trace Viewer и CI",
)

# Три живых формата задачи: подсказка модели и подпись в сообщении игроку.
WRITE_TASK_TYPE = "✍️ Напиши код"
BUG_TASK_TYPE = "🐞 Найди баг в коде"
PREDICT_TASK_TYPE = "🔮 Что произойдёт при запуске?"
PLAYWRIGHT_TASK_TYPES: tuple[str, ...] = (
    WRITE_TASK_TYPE,
    BUG_TASK_TYPE,
    PREDICT_TASK_TYPE,
)


@dataclass(frozen=True)
class PlaywrightTask:
    """Одна задача раунда: тема, формат, условие, эталон и разбор."""

    topic: str
    task_type: str
    prompt_text: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class PlaywrightVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


# Системные промпты ниже.
SYSTEM_PLAYWRIGHT_GEN_PROMPT = """
Ты — опытный AQA-инженер (Python + Playwright), который ведёт тренажёр по UI-автотестам.
Стек строго Python: библиотека Playwright через API `playwright.sync_api` или
`playwright.async_api` и плагин `pytest-playwright`. Примеры на TypeScript или
JavaScript не используй никогда.

Сложность задачи строго соответствует уровню, указанному в задании: для Junior не
усложняй задачу сверх базовых локаторов, ожиданий и ассертов.

Придумай ОДНУ учебную задачу в одном из трёх живых форматов:
1. "✍️ напиши код" — дано ТЗ обычным текстом (что проверить на странице,
   какие шаги пользователя и ожидаемый результат): написать тест на pytest +
   Playwright.
2. "🐞 найди баг в коде" — дан небольшой тест с КЛАССИЧЕСКОЙ ловушкой: локатор без
   `strict`-совместимости (совпадает несколько элементов), `sleep` вместо
   автоожидания, `page.query_selector` вместо `page.get_by_*`, ассерт без `expect`,
   первый текстинпут вместо `get_by_label`, мок, настроенный после действия,
   `expect_response` внутри `with` не для того запроса, скрытый iframe.
3. "🔮 что произойдёт при запуске?" — дан короткий тест с неочевидным результатом
   (strict mode violation, таймаут из-за мока/ожидания, не тот элемент, гонка
   между кликом и навигацией, `expect_response` ловит не тот запрос).

Требования к задаче:
1. Условие самодостаточно: URL-заглушка, разметка страницы или её фрагмент,
   шаги и ожидаемое поведение даны в тексте.
2. Задача решается за 2–5 минут, без внешних знаний о конкретном сайте.
3. "topic" — название темы из переданного списка тем (дословно).
4. "task_type" — одна из трёх строк формата: "✍️ напиши код",
   "🐞 найди баг в коде", "🔮 что произойдёт при запуске?".
5. "prompt_text" — текст условия для игрока обычным текстом БЕЗ HTML-тегов и без
   markdown-обёрток: разметка/листинг, затем требование.
6. "answer" — эталон в HTML: листинг кода внутри тега <code>...</code> (для формата
   «🐞» — исправленный код и абзац «В чём баг: ...»; для «🔮» — что произойдёт и
   почему), затем краткий разбор краевых случаев (strict mode, ожидания, flakiness).
7. Язык объяснений: строго русский. Идентификаторы и методы Playwright — английские.
8. Не используй HTML-теги (<p>, <br>, <b> и т.п.) внутри значений JSON —
   форматируй абзацы только переносами строк (кроме <code> внутри "answer").

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "task_type": "✍️ напиши код",
  "prompt_text": "Условие задачи",
  "answer": "Эталон и разбор в HTML"
}
""".strip()


SYSTEM_PLAYWRIGHT_CHECK_PROMPT = """
Ты — требовательный, но справедливый опытный AQA-ревьюер ответов по Playwright.
Оцени ответ игрока на задачу тренажёра по UI-автотестам на Python
(`playwright.sync_api` / `playwright.async_api`, pytest-playwright) строго по
уровню сложности, указанному в задании: не предъявляй к Junior требования более
высоких уровней.

Правила оценки:
1. is_correct = true, если ответ эквивалентен эталону по смыслу: принимается
   ЛЮБОЙ корректный вариант — другой локатор (`get_by_role` вместо `get_by_test_id`),
   sync API вместо async, свой вариант мока, — если тест проверяет то же поведение.
2. Отдельно проверь краевые случаи: уникальность локатора и strict mode, отсутствие
   `page.wait_for_timeout`/`sleep` вместо автоожиданий, веб-ассерты `expect` вместо
   голых проверок, порядок настройки `page.route`, ожидание нужного запроса,
   корректный вызов в async-тесте.
3. is_partial = true, если игрок ухватил идею, но есть ошибка в краевом случае или
   неверная конструкция. При is_partial=true is_correct=false.
4. is_correct = false и is_partial = false, если ответ неверный или не по теме.
5. reply — обратная связь по-русски, 2–4 предложения: сначала похвали за верные
   мысли (конкретно), затем назови недостающий нюанс или ошибку и нужный метод
   Playwright. Не пересказывай эталон целиком.
6. Учти формат задачи: для «🔮 что произойдёт» ответ — объяснение результата, для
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
    """Приводит формат задачи от модели к подписи из ``PLAYWRIGHT_TASK_TYPES``."""
    lowered = value.strip().lower()
    if "баг" in lowered or "🐞" in value:
        return BUG_TASK_TYPE
    if "произойдёт" in lowered or "произойдет" in lowered or "🔮" in value:
        return PREDICT_TASK_TYPE
    if "напиш" in lowered or "✍" in value:
        return WRITE_TASK_TYPE
    return random.choice(PLAYWRIGHT_TASK_TYPES)


async def generate_playwright_task(
    topic: str | None = None,
    exclude_tasks: list[str] | None = None,
    *,
    temperature: float = 0.9,
    level: ItLevel = ItLevel.MIDDLE,
) -> PlaywrightTask:
    """Генерирует одну задачу Playwright-тренажёра.

    ``topic`` — выбранная тема из ``PLAYWRIGHT_TOPICS`` (``None`` — любая тема);
    ``exclude_tasks`` — уже сыгранные условия, их модель повторять не должна;
    ``level`` — уровень сложности задачи и эталонного разбора.
    Промпт длинный, но содержательный: список тем — только для контекста.
    """
    chosen_topic = (
        topic if topic in PLAYWRIGHT_TOPICS else random.choice(PLAYWRIGHT_TOPICS)
    )
    task_type = random.choice(PLAYWRIGHT_TASK_TYPES)
    instruction = (
        "Придумай одну задачу по UI-автотестам на Python + Playwright "
        f"в формате «{task_type}» по теме «{chosen_topic}».\n"
        f"{build_level_hint(level)}\n"
        "Остальные темы тренажёра (для контекста): "
        f"{'; '.join(PLAYWRIGHT_TOPICS)}."
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_tasks or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_PLAYWRIGHT_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            raw_topic = str(data["topic"]).strip()
            return PlaywrightTask(
                topic=raw_topic or chosen_topic,
                task_type=_normalize_task_type(str(data.get("task_type", task_type))),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для задачи Playwright-тренажёра")


async def check_playwright_answer(
    task_text: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> PlaywrightVerdict:
    """Оценивает ответ игрока с позиции AQA-ревьюера нужного уровня.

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
            SYSTEM_PLAYWRIGHT_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return PlaywrightVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа Playwright")


def verdict_label(verdict: PlaywrightVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "PLAYWRIGHT_TASK_TYPES",
    "PLAYWRIGHT_TOPICS",
    "PlaywrightTask",
    "PlaywrightVerdict",
    "check_playwright_answer",
    "generate_playwright_task",
    "verdict_label",
]
