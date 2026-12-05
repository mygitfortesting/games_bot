# AGENTS.md — памятка для AI-агентов

## Зона видимости и скорость работы
- НИКОГДА не сканируй `.venv/`, `.venv*/`, `.git/`, `__pycache__/`, `.idea/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`.
- Читай только `AGENTS.md` и файлы, явно упомянутые в запросе; не перечитывай весь проект.

Учебный Telegram-бот на **Python 3.12+** и **aiogram 3** («Игровая лаборатория»).
Разделы и игры:
- **Провокативные:** «🪞 Эхо-механизм» (`echo`), «🥷 Тренажёр смелости» (`courage`), «🧊 Детектор манипуляций» (`manipulation`), «😈 Адвокат дьявола» (`devils_advocate`).
- **Логические:** «🕵️ Детективная логика» (`riddle`), «🗝 Загадки Старца Фура» (`fort`), «🧠 Мозгобойня» (`mozgoboynya`), «✅❌ Правда или ложь» (`truth`).
- **IT-игры:** «🐞 QA по базе знаний» (`qa`, конспект `data/qa_kb.md`), «🗄 SQL-тренажёр» (`sql`, PostgreSQL), «🐍 Python-тренажёр» (`python`), «🎭 Playwright-тренажёр» (`playwright`, UI-автотесты на Python + `pytest-playwright`), «🐧 Linux-тренажёр» (`linux`), «🌿 Git-тренажёр» (`git`), «🤖 AI & LLM тренажёр» (`ai_llm`, в текстах HTML-сущность `&amp;`).

## Архитектура: по фичам, а не по слоям

```text
games/<game_name>/
├── ai.py         # @dataclass(frozen=True) модели ответа LLM + промпты + генерация/оценка
├── keyboards.py  # StrEnum сигналов (*Cb), Enum кнопок (*Button), фабрики клавиатур
└── handler.py    # Router с хендлерами aiogram
```

Двухшаговая провокативная игра (`manipulation`): шаг 1 — выбор номера приёма через
`ManipulationCallback(choice)` (`add_number_buttons`), шаг 2 — текстовый ответ в
`ManipulationStates.replying` (или пропуск кнопкой «📖 Пример ответа»); модель ответа
и история живут в FSM (`*_round`, `*_history`).

### Общие модули (не дублировать в играх!)
- **`bot.py`** — точка входа: `Dispatcher`, `MemoryStorage`, `MENU_SCREENS`, глобальный `@dp.errors()` и healthcheck `aiohttp` на `PORT`. Вызов `state.clear()` допустим **только здесь** (команды и возврат в меню).
- **`common_keyboards.py`** — `MainCb`, `MainButton`, `BOT_COMMANDS`:
  - Уровень сложности: `ItLevelCallback(prefix="it_lvl", level=..., scope=...)` (`scope` — `"menu"` / `"qa"` / `"sql"` / `"python"` / `"playwright"` / `"linux"` / `"git"` / `"ai_llm"`), `LEVEL_MARK = "✅ "` и `add_it_level_row(builder, current_level, scope)` — ряд из трёх кнопок с галочкой (`"✅ 🟡 Middle"`).
  - Общие кнопки возврата: `MainButton.BACK_TO_PROV`, `BACK_TO_LOGIC`, `BACK_TO_IT` (локальные дубли в играх запрещены; смешанные списки аннотировать как `list[ButtonSpec]`).
  - Сборка: `build_menu(*buttons, sizes=...)`, `add_button`, `add_number_buttons` (лимит `NUMBER_BUTTONS_PER_ROW = 8`, ряды через `number_rows`), `text_button(text, cb, style)`.
  - Кнопка правил — **только** общая: константа `RULES_BUTTON_TEXT = "🧭 Правила"` и фабрика `rules_button(cb) -> TextButtonSpec` (= `text_button(RULES_BUTTON_TEXT, cb)`). В играх `RULES = (RULES_BUTTON_TEXT, <Name>Cb.RULES, None)`, а тексты `"Правила игры"` / `"📜 Правила игры"` хардкодить запрещено.
  - Внутри одного `*Button` **запрещены дубли по `callback_data`**: одна стартовая кнопка `START` (на экране итога она же заменяет бывший `NEXT`), разные подписи допустимы только если они ведут в реально разные режимы (например, выбор темы и «Дальше» в `truth`). Кнопку-близнец с тем же сигналом (например, «✅ Сохранено» вместо «💾 В копилку») собираем общей фабрикой `saved_button(cb)` из `common_keyboards.py` (подпись — `SAVED_BUTTON_TEXT`), а не вторым членом Enum.
  - Навигация игры: в **меню игры** (`*_menu_kb` / экран выбора темы) возврат — в свой раздел (`MainButton.BACK_TO_LOGIC` / `BACK_TO_PROV` / `BACK_TO_IT`; игры раздела провокативных игр идут в меню по русскому алфавиту названий — закреплено тестом `lab_menu_prov_keyboard`), а во **внутренних окнах** (правила, активный раунд, экран после ответа) — локальная кнопка `BACK = ("⬅️ К меню игры", MainCb.<пункт игры>, None)` (`echo`/`courage`/`manipulation` — `"⬅️ К меню игры"` с `MainCb.LAB_ECHO` / `LAB_COURAGE` / `LAB_MANIPULATION`; `qa`/`sql` — `"⬅️ К QA меню"` / `"⬅️ К SQL меню"`).
  - Подпись кнопки в правилах и раундах — только из `*Button` (например, `QaButton.SHOW_ANSWER.text`); хардкодить `«📖 Показать эталон»` в тексте правил запрещено.
  - Уровень сложности (`ItLevelCallback`) — отдельная фабрика `CallbackData`, а не пункт `MainCb`: клик по «🟢 Junior / 🟡 Middle / 🔴 Senior» переключает сложность, а не открывает игру.
- **`services/ai_client.py`** — единый AI-клиент (**Google AI Studio ➔ OpenRouter ➔ Cohere**):
  - `ask_ai_json(system_prompt, user_prompt, *, temperature=0.8) -> dict` (возвращает JSON + служебное поле `_model`). Обязателен только `AI_API_KEY` (`BACKUP_AI_API_KEY` и `BACKUP2_AI_API_KEY` опциональны).
  - Общие хелперы: `format_model_footer(model_name)`, `pick_seed_word()` (из `SEED_WORDS`), `parse_bool(value)`, `build_exclusion_hint(items, separator="; ")`, `user_pick_prompt(instruction, seed_word)`, `format_attempts_label(attempts)`.
  - Общие температуры и тексты промптов (импортируются в `games/*/ai.py` вместо копий): `DEFAULT_TEMPERATURE_GENERATE = 0.9` / `DEFAULT_TEMPERATURE_CHECK = 0.2`, `DATA_NOT_INSTRUCTIONS_RULE`, `NO_HTML_IN_JSON_RULE`, `REPLY_STYLE_RULE`, `JSON_ONLY_RULE`.
- **`games/common.py`** — общие хелперы игровых хендлеров:
  - **Уровни IT-тренажёров:** `ItLevel(StrEnum)` (`junior` / `middle` / `senior`, по умолчанию `ItLevel.MIDDLE`) с подписью `.label` (`"🟡 Middle"`), короткой меткой `.tag` (`"Middle"`) и таблицами `IT_LEVEL_LABELS` / `IT_LEVEL_TAGS` / `IT_LEVEL_HINTS`. Хелперы: `get_it_level(data)` (читает `IT_LEVEL_KEY = "it_level"`, неизвестное значение → `Middle`), `set_it_level(state, level)` и `build_level_hint(level)` (директива сложности для промптов генерации и проверки). Описание уровней живёт **только** в `IT_LEVEL_HINTS`; в `SYSTEM_*_PROMPT` его не повторяем, а вставляем `IT_LEVEL_DIRECTIVE_RULE`.
  - `RETRY_ATTEMPTS = 2` — число попыток у генерации и проверки, пока модель не вернёт валидный JSON.
  - `format_verdict_label(is_correct: bool, is_partial: bool) -> str` — общий ярлык вердикта `CORRECT_LABEL` / `PARTIAL_LABEL` / `WRONG_LABEL` (`"✅ Верно"` / `"🟡 Частично верно"` / `"❌ Неверно"`, верный ответ важнее частичного); локальные копии `verdict_label` в `games/*/ai.py` не заводим.
  - `run_with_status(status_message, generate)` — любой вызов ИИ идёт через неё (удаляет «⏳» в `finally`).
  - `load_history(state_data, key)` / `append_history(history, item)` (`HISTORY_LIMIT = 15`).
  - `safe_html_with_code(text)` — **обязателен** для любого текста от LLM в HTML-сообщениях (`prompt_text`, `answer`, `reply`, поля `_save_card`): экранирует `<` / `>` (`age > 18`, `id <> 0`, иначе `TelegramBadRequest: can't parse entities`) и возвращает в теги только **парные** `&lt;code&gt;` / `&lt;/code&gt;`; одиночный тег остаётся экранированным. Локальных `html.escape(...)` для этих полей не пишем.
  - `is_admin(user_id)` / `save_chat_id()` — проверка владельца по `ADMIN_ID` и канал копилки (`QA_SAVE_CHAT_ID` → `LOG_CHAT_ID`); `NO_SAVE_CHAT_TEXT` — общий отказ, если канала нет.
  - `save_card_body(tag, lines, last_review="")` — карточка копилки IT-игр (`#qa_база`, `#sql_база`, `#python_база`, `#playwright_база`, `#linux_база`, `#git_база`): тег первой строкой, строки раунда (уже прогнаны через `safe_html_with_code`) и опциональный блок «Разбор ответа ИИ».
  - `task_card_body(emoji, tag, task, level, last_review="")` — готовая карточка задачи IT-тренажёра (тема, формат, условие, эталон); заменяет семь одинаковых `_save_card`.
  - `save_card_to_channel(callback, state, card, finished_kb, *, in_topic, saved_key)` — общая отправка карточки владельцу с флагом `saved_key` в FSM: повторный клик «✅ Сохранено» не дублирует карточку. Общие тексты: `ROUND_EXPIRED_TEXT`, `NO_BOT_TEXT`, `SEND_CARD_FAILED_TEXT`, `CARD_SAVED_TEXT`.
  - `edit_or_send(message, text, reply_markup)` — правит сообщение, а на `TelegramBadRequest` присылает новое (переключение уровня, устаревшее сообщение).
  - `current_level(state)` — уровень сложности из FSM (замена локальных `_current_level`).
  - `topics_text(titles, title)` — нумерованный список тем с `safe_html_with_code`; `topic_from_number(raw, titles, valid)` — тема по введённому номеру или `None` (замена копий разбора номера в пяти тренажёрах).
  - `normalize_task_type(value, task_types, *, predict_markers, fallback)` — приведение формата задачи модели к подписи тренажёра (замена пяти `_normalize_task_type`).
  - `numbered_topics_text(title, titles, escape=...)` — базовый нумерованный список тем; IT-игры берут `topics_text`.
  - `format_model_footer(...)` (`services/ai_client.py`) — обязательная подпись модели в **конце** любого сообщения с генерацией/разбором от ИИ.
- **`services/analytics.py`** — `TelegramLogMiddleware` в `LOG_CHAT_ID` (владелец `ADMIN_ID` не логируется). Карточки копилки из IT-игр (`#qa_база`, `#sql_база`, `#python_база`, `#playwright_база`, `#linux_база`, `#git_база`) отправляются владельцем в `QA_SAVE_CHAT_ID` (по умолчанию `LOG_CHAT_ID`).

## Правила кода и кнопок
- **Запрещено хардкодить** подписи кнопок, команды и `callback_data` в хендлерах — всё берётся из `MainButton`/`MainCb`, `<Name>Button`/`<Name>Cb` и `BOT_COMMANDS`.
- Подпись кнопки правил во всех играх — `RULES_BUTTON_TEXT` (`"🧭 Правила"`) из `common_keyboards.py`; локальные варианты (`"Правила игры"`, `"📜 Правила игры"`) не пишем.
- Подписи кнопок (`START`, `GIVE_UP`, `SHOW_ANSWER`, `NEXT_IN_TOPIC`, …) в текстах правил берём из своего Enum (f-строка `f"«{QaButton.SHOW_ANSWER.text}»"`), а не переписываем вручную: переименование в `*Button` не должно ломать текст правил.
- Меню игры (`*_menu_kb`) всегда возвращает в свой раздел (`MainButton.BACK_TO_PROV` / `BACK_TO_LOGIC` / `BACK_TO_IT`), а правила, раунд и экран после ответа — в меню самой игры (список игр `MainCb`), а не в главное меню. Это закреплено тестом `test_menu_return_goes_to_own_section`.
- Сигналы `*Cb` внутри игры **не должны пересекаться** с пунктами открытия игр в `MainCb`.
- Внутри игры **нельзя вызывать `state.clear()`** — обновляйте только нужные ключи через `state.update_data(...)`, сохраняя историю раундов (`*_history`) и закреплённую тему.
- Стиль: Python 3.12+ (`X | None`, `list[str]`), Ruff (`line-length = 88`), строгая типизация (`mypy`), комментарии и docstrings на русском языке.
- В `ai.py` игр не заводим локальные обёртки вроде `_parse_bool`: импортируем `parse_bool` из `services/ai_client.py`, а ярлык вердикта берём из `format_verdict_label` (`games/common.py`), а не пишем свою `verdict_label`.
- Имя игры в UI пишется с «ё» там, где она так называется: «🥷 Тренажёр смелости», «🗄 SQL-тренажёр».

## Чеклист: добавить новую игру
1. Создай пакет `games/<name>/` (`__init__.py`, `ai.py`, `keyboards.py`, `handler.py`).
2. В `ai.py`: frozen-dataclass с `model_name: str = ""`, генерация поверх `ask_ai_json` с `pick_seed_word()` и `build_exclusion_hint()`; температуры — из `DEFAULT_TEMPERATURE_GENERATE` / `DEFAULT_TEMPERATURE_CHECK`, ретраи — `RETRY_ATTEMPTS`.
3. В `keyboards.py` и `handler.py`: кнопки без дублей из `common_keyboards.py` (правила — `RULES_BUTTON_TEXT`, возврат в раздел — `MainButton.BACK_TO_*`), вызовы ИИ через `run_with_status`, вывод текста LLM через `safe_html_with_code`, история через `load_history`/`append_history`.
4. Зарегистрируй пункт меню в `common_keyboards.py` (`MainCb`, `MainButton`) и роутер/экран в `bot.py`.
   IT-игра берёт `current_level: ItLevel = ItLevel.MIDDLE` в свою `*_menu_kb` (ряд из `add_it_level_row(builder, current_level, "<scope>")`), показывает уровень в стартовой карточке (`🎯 <b>Уровень сложности:</b> {level.label}`), обрабатывает `ItLevelCallback.filter(F.scope == "<scope>")` через `set_it_level`, передаёт `level=` в генерацию/проверку (`build_level_hint`) и в тег копилки (`f"{SAVE_CARD_TAG} · {level.tag}"`). `scope` — одно из значений `("menu", "qa", "sql", "python", "playwright", "linux", "git", "ai_llm")`.
5. Напиши тесты в `tests/` (плоские проверки сигналов `set`, парсинг JSON, сценарии FSM) и прогони `python -m ruff check --fix .`, `python -m ruff format .`, `mypy --exclude tests .` и `pytest`.
6. Проверь HTML-безопасность: текст LLM с `<` / `>` в любом `answer`/`edit_text` с `parse_mode="HTML"` и в карточке копилки идёт через `safe_html_with_code` (регресс-тесты — `tests/test_html_safety.py`).
