# AGENTS.md — памятка для AI-агентов

## Зона видимости и скорость работы
- НИКОГДА не сканируй и не читай каталоги `.venv_old`, `.git/`, `__pycache__/`, `.idea/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`.
- Для новых задач читай только `AGENTS.md` и те файлы, которые явно упомянуты в запросе; не перечитывай весь проект без необходимости.

Учебный Telegram-бот на **Python 3.12+** и **aiogram 3** («Игровая лаборатория»).
Три раздела:
- **Провокативные игры:** «🪞 Эхо-механизм» (`echo`), «🥷 Тренажёр смелости» (`courage`).
- **Логические игры:** «🕵️ Детективная логика» (`riddle`), «🗝 Загадки Старца Фура» (`fort`), «🧠 Мозгобойня» (`mozgoboynya`), «✅❌ Правда или ложь» (`truth`).
- **IT-игры:** «🐞 QA по базе знаний» (`qa`), «🗄 SQL-тренажёр» (`sql`).

Генерация и оценка — через OpenAI-совместимые API: основной **Google AI Studio** + автоматические резервы **OpenRouter** и **Cohere** (клиент построен на OpenAI SDK).

## Архитектура: по фичам, а не по слоям

Каждая игра — самодостаточный пакет `games/<game_name>/`:

```text
games/<game_name>/
├── ai.py         # dataclass-модели ответа LLM + system-промпты + функции генерации/оценки
├── keyboards.py  # StrEnum сигналов (*Cb), Enum кнопок (*Button), фабрики клавиатур
└── handler.py    # Router с хендлерами aiogram (callback_query / message)
```

Пакет может содержать и дополнительные модули без ИИ: в `games/qa/` есть
`kb_loader.py` — чистый парсер конспекта `data/qa_kb.md` на `pathlib` и `re`
(`KbSection`, `parse_kb`, `load_kb_sections`).

Общие хелперы самих игр живут в `games/common.py` (вне пакетов игр).

Общие части:

- `bot.py` — точка входа: `Dispatcher`, `MemoryStorage`, подключение роутеров игр, главное меню (экраны разделов/игр — в `MENU_SCREENS`: `MainCb -> (текст, фабрика клавиатуры)`), глобальный перехватчик ошибок `@dp.errors()` (единое уведомление при сбое ИИ без дублей) и встроенный healthcheck-веб-сервер `aiohttp` на `PORT` для деплоя на Render. Только здесь (меню, `/start`, `/prov`, `/logic`, `/it`, кнопка «⬅️ Главное меню») допустим `state.clear()`.
- `common_keyboards.py` — общие кнопки и хелперы клавиатур:
  - `MainCb` (сигналы меню), `MainButton` (кнопки меню), команды `BOT_COMMANDS`;
  - `ButtonSpec` (Protocol с полями `text`/`cb`/`style`) и `TextButtonSpec` + фабрика `text_button(text, cb, style)` — для кнопок, у которых `callback_data` упаковывает `CallbackData` (номера вариантов, темы викторины);
  - сборка — `build_menu(*buttons, sizes=...)`, а в готовый билдер — `add_button` / `add_number_buttons`;
  - **общий лимит кнопок-номеров** — `NUMBER_BUTTONS_PER_ROW = 8`: это значение по умолчанию для `per_row` в `add_number_buttons`, а раскладку рядов считает хелпер `number_rows(count, per_row=NUMBER_BUTTONS_PER_ROW)`. Свои `*_PER_ROW` в играх не заводим: сетки номеров собираются этим лимитом.
- `services/ai_client.py` — **единый AI-клиент** для всего проекта: функция `ask_ai_json(system_prompt, user_prompt, *, temperature=0.8) -> dict`.
  - Адреса и цепочки моделей заданы по умолчанию в коде (`DEFAULT_PRIMARY_BASE_URL`, `DEFAULT_FALLBACK_MODELS`, `DEFAULT_BACKUP_*`, `DEFAULT_BACKUP2_*`), поэтому из переменных окружения обязателен только `AI_API_KEY` (плюс опциональные `BACKUP_AI_API_KEY` для OpenRouter и `BACKUP2_AI_API_KEY` для Cohere).
  - Перебор моделей и провайдеров идёт автоматически по цепочке: **Google AI Studio ➔ OpenRouter ➔ Cohere**.
  - Вырезает JSON из ответа модели (`strict=False`, лишний текст вокруг `{...}` допустим).
  - В ответе добавляет служебное поле `_model` (`"провайдер/модель"`); для вывода игроку используйте публичную `format_model_footer(model_name) -> str` (вернёт `"\n\n🤖 <code>…</code>"` или пустую строку), а не локальные копии.
  - Хранит **общий кортеж `SEED_WORDS`** (слова-ассоциации для творческих промптов) и функцию `pick_seed_word() -> str`: **все будущие игры берут слова-ассоциации оттуда**, а не держат свои копии.
  - Игры **не создают свои клиенты** — только вызывают `ask_ai_json`.
  - Общие хелперы игровых промптов и разбора ответов LLM (используйте их вместо локальных копий в `games/*/ai.py`): `parse_bool(value)` («true/1/yes/да» → `bool`), `build_exclusion_hint(items, separator="; ")` (строка «СТРОГИЙ ЗАПРЕТ» с уже сыгранными раундами; пустой список → `""`), `user_pick_prompt(instruction, seed_word)` (промпт с творческим словом), `format_attempts_label(attempts)` («Попыток: N»).
- `games/common.py` — общие хелперы хендлеров игр:
  - `run_with_status(status_message, generate)` — ждёт `generate()` и в `finally` удаляет статусную плашку «⏳» (ошибки `TelegramBadRequest` подавляются). **Любой вызов ИИ в хендлере идёт через неё**, включая оценку ответа игрока.
  - `load_history(state_data, key)` / `append_history(history, item)` — чтение и пополнение истории раундов в FSM; `HISTORY_LIMIT = 15` — общий лимит для всех игр (игры больше не держат свои `*_HISTORY_LIMIT`).
- `services/analytics.py` — **тихая лента событий**: `TelegramLogMiddleware(BaseMiddleware)` подключён в `bot.py` через `dp.update.outer_middleware(...)`, распознаёт команду (`/start`, `/prov`, `/logic`, `/help`), нажатие кнопки (расшифровка `callback_data` в человекочитаемое название, иначе — сам `callback_data`) и текстовый ответ в игре, после чего фоново (`asyncio.create_task`) шлёт короткое сообщение в приватный канал `LOG_CHAT_ID` через `bot.send_message(..., disable_notification=True)` и обновляет закреплённую сводку статистики. Действия владельца (`ADMIN_ID`) не логируются. Без `LOG_CHAT_ID` — тихий режим. Любые ошибки ленты глотаются и не влияют на бота.
  - **Копилка QA (`games/qa/`)**: для владельца (`ADMIN_ID`) после проверки ответа или раскрытия эталона в клавиатуре `qa_finished_kb(can_save=..., saved=...)` появляется кнопка «💾 В копилку» (`QaCb.SAVE`). Хендлер `save_qa_card` отправляет HTML-карточку «тема / вопрос / эталон / разбор ответа ИИ» в канал `QA_SAVE_CHAT_ID` (по умолчанию — `LOG_CHAT_ID`) с тегом `#qa_база`, затем меняет кнопку на «✅ Сохранено». Последний разбор ИИ хранится в FSM по ключу `REVIEW_KEY` (`qa_last_review`).
  - **Выбор темы QA (`games/qa/`)**: кнопка «📚 Выбрать тему» (`QaCb.TOPICS`) открывает нумерованный список разделов конспекта, названия тем сохраняются в FSM по ключу `TOPICS_KEY` (`qa_topics_list`). Номер темы — параметризованная фабрика `QaTopicCallback(CallbackData, prefix="qa_topic")` с полем `index`; хендлер `start_topic_question` сверяет индекс с сохранённым списком и текущими разделами (с проверкой границ), затем вызывает `_ask_question(..., section=chosen_section)`. Клавиатуру номеров собирает `qa_topics_kb(total)` через `add_number_buttons`.
  - **SQL-тренажёр (`games/sql/`)**: игра повторяет UX QA-игры, но темы — фиксированный кортеж `SQL_TOPICS` в `games/sql/ai.py` (6 тем PostgreSQL), а не конспект. `generate_sql_task(topic, exclude_tasks)` (диалект PostgreSQL) чередует три формата: «✍️ Напиши запрос», «🐞 Найди баг в запросе», «🔮 Что вернёт / сделает запрос?», эталон — SQL в `<code>` + разбор краевых случаев; `check_sql_answer` оценивает ответ с позиции Senior QA / Backend (принимает эквивалентные CTE/подзапрос/JOIN). Сигналы — `SqlCb`, кнопки — `SqlButton`, номер темы — `SqlTopicCallback(prefix="sql_topic")`; списки тем через `sql_topics_kb(total)` + `add_number_buttons`. Ключи FSM: `sql_round`, `sql_history`, `sql_task_history`, `sql_topics_list`, `sql_pinned_topic`, `sql_answer_shown`, `sql_last_review`. Копилка владельца — та же семантика, что в QA, с тегом `#sql_база` в `QA_SAVE_CHAT_ID` / `LOG_CHAT_ID`.

## Правила кнопок и сигналов

- Сигналы (callback_data) — `StrEnum` с суффиксом `*Cb` (`EchoCb`, `CourageCb`, `FortCb`, `RiddleCb`, `MozgCb`, `TruthCb`, `QaCb`, `SqlCb`, `MainCb`). Значения вида `"lab:echo-start"`.
- Кнопки — `Enum` с суффиксом `*Button`, кортеж `(text, cb, style)`, поля `text`, `cb`, `style` назначаются в `__init__`.
- Для параметризованных колбэков — фабрика `CallbackData` с `prefix` (например `EchoCallback(CallbackData, prefix="echo")`, `QaTopicCallback(CallbackData, prefix="qa_topic")`, `SqlTopicCallback(CallbackData, prefix="sql_topic")`), фильтр в хендлере — `EchoCallback.filter()`, упаковка — `.pack()`.
- Клавиатуры собираются только через `build_menu` / `add_button` / `add_number_buttons` из `common_keyboards.py`, раскладка задаётся `sizes=(...)`; сетки номеров — всегда с общим лимитом `NUMBER_BUTTONS_PER_ROW` (ряды считает `number_rows`).
- Если в один билдер попадают и кнопки `Enum`, и кнопки с параметризованным `callback_data`, вторые оборачиваются через `text_button(...)` и добавляются `add_button` — `ButtonSpec` не «натягивается» на `Enum` сторонним классом.
- Хендлеры фильтруются по `F.data == EchoCb.START` (простые) или `EchoCallback.filter()` (параметризованные).

## Правила FSM и защиты от повторов

- При старте нового раунда внутри игры **нельзя вызывать `await state.clear()`** — обновляйте только ключи текущего раунда через `await state.update_data(...)`, чтобы не стирать историю прошлых ответов (`*_history`) игрока в `FSMContext`. Раунд закрывается через `await state.set_state(None)`.
- Передавайте историю последних ответов (`exclude_items`) и слово-импульс `pick_seed_word()` в `user_prompt` генерации раунда; историю читайте через `load_history`, пополняйте через `append_history`.

## Стиль кода

- Линтер и форматтер — **Ruff** (настройки в `pyproject.toml`: `E, F, I, UP, B, SIM`, line-length 88, target py312). Команды: `ruff check .` и `ruff format .`.
- Строгая типизация: аннотируй все функции и переменные; `from __future__` не нужен (Python 3.12), используй современный синтаксис (`X | None`, `list[str]`).
- Комментарии и docstrings — **на русском языке** (проект учебный).
- Название кнопок, тексты и имена роутеров менять без необходимости не нужно.
- **Запрещено хардкодить в локальных переменных модулей текстовые названия кнопок, команд и callback-сигналов.** Любые подписи, меню команд и `callback_data` берутся только из общих `Enum` (`MainButton`, `MainCb`, `<Name>Button`, `<Name>Cb`) и общих констант (`BOT_COMMANDS` в `common_keyboards.py`). Словари вида «сигнал → название» руками не пишутся, а собираются из этих `Enum` (например `{btn.cb: btn.text for btn in ...}` или через `BOT_COMMANDS`), иначе при переименовании кнопки останется рассинхронизированное второе место.
- LLM-ответы парсим в `@dataclass(frozen=True)` модели в `ai.py` (сохраняя `model_name: str = data.get("_model", "")`); JSON-парсинг всегда через `ask_ai_json`, ретраи — цикл `for attempt in range(2)`.
- Не заводите локальные копии общих хелперов (`_parse_bool`, «СТРОГИЙ ЗАПРЕТ», подпись сработавшей модели, лимит истории) и не держите неиспользуемые `logger`, константы и импорты.

## Чеклист: добавить новую игру

1. Создай пакет `games/<name>/` с `__init__.py`, `ai.py`, `keyboards.py`, `handler.py`.
2. В `ai.py`: `@dataclass(frozen=True)` модель раунда с полем `model_name: str = ""`, system-промпт с требованием «СТРОГО JSON», функция `generate_<name>_round()` поверх `ask_ai_json` (с `pick_seed_word()`, `user_pick_prompt()` и `build_exclusion_hint()`); разбор булевых — через `parse_bool`.
3. В `keyboards.py`: `<Name>Cb(StrEnum)`, `<Name>Button(Enum)`, при необходимости `<Name>Callback(CallbackData, prefix="<name>")`, фабрики клавиатур через `build_menu` (`text_button` — для параметризованных кнопок).
4. В `handler.py`: `<name>_router = Router()`, хендлеры правил/старта/ответа с использованием `run_with_status`, `load_history` / `append_history` из `games/common.py` и `format_model_footer` из `services/ai_client.py` (без `state.clear()`).
5. Добавь пункт меню в `MainCb` + `MainButton` (`common_keyboards.py`), экран в `MENU_SCREENS` (`bot.py`) и подключи роутер: `dp.include_router(<name>_router)`.
6. Добавь кнопки игры в `BUTTON_ENUMS` (`services/analytics.py`): лента событий и дашборд подхватят их автоматически.
7. Добавь тесты в `tests/` (клавиатуры, парсинг JSON-модели) и прогони `ruff check --fix .`, `ruff format .`, `mypy --exclude tests .` и `pytest` — без ошибок и предупреждений.
