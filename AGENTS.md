# AGENTS.md — памятка для AI-агентов

## Зона видимости и скорость работы
- НИКОГДА не сканируй `.venv/`, `.venv*/`, `.git/`, `__pycache__/`, `.idea/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`.
- Читай только `AGENTS.md` и файлы, явно упомянутые в запросе; не перечитывай весь проект.

Учебный Telegram-бот на **Python 3.12+** и **aiogram 3** («Игровая лаборатория»).
Разделы и игры:
- **Провокативные:** «🪞 Эхо-механизм» (`echo`), «🥷 Тренажёр смелости» (`courage`).
- **Логические:** «🕵️ Детективная логика» (`riddle`), «🗝 Загадки Старца Фура» (`fort`), «🧠 Мозгобойня» (`mozgoboynya`), «✅❌ Правда или ложь» (`truth`).
- **IT-игры:** «🐞 QA по базе знаний» (`qa`, конспект `data/qa_kb.md`), «🗄 SQL-тренажёр» (`sql`, PostgreSQL).

## Архитектура: по фичам, а не по слоям

```text
games/<game_name>/
├── ai.py         # @dataclass(frozen=True) модели ответа LLM + промпты + генерация/оценка
├── keyboards.py  # StrEnum сигналов (*Cb), Enum кнопок (*Button), фабрики клавиатур
└── handler.py    # Router с хендлерами aiogram
```

### Общие модули (не дублировать в играх!)
- **`bot.py`** — точка входа: `Dispatcher`, `MemoryStorage`, `MENU_SCREENS`, глобальный `@dp.errors()` и healthcheck `aiohttp` на `PORT`. Вызов `state.clear()` допустим **только здесь** (команды и возврат в меню).
- **`common_keyboards.py`** — `MainCb`, `MainButton`, `BOT_COMMANDS`:
  - Общие кнопки возврата: `MainButton.BACK_TO_PROV`, `BACK_TO_LOGIC`, `BACK_TO_IT` (локальные дубли в играх запрещены; смешанные списки аннотировать как `list[ButtonSpec]`).
  - Сборка: `build_menu(*buttons, sizes=...)`, `add_button`, `add_number_buttons` (лимит `NUMBER_BUTTONS_PER_ROW = 8`, ряды через `number_rows`), `text_button(text, cb, style)`.
  - Кнопка правил — **только** общая: константа `RULES_BUTTON_TEXT = "🧭 Правила"` и фабрика `rules_button(cb) -> TextButtonSpec` (= `text_button(RULES_BUTTON_TEXT, cb)`). В играх `RULES = (RULES_BUTTON_TEXT, <Name>Cb.RULES, None)`, а тексты `"Правила игры"` / `"📜 Правила игры"` хардкодить запрещено.
  - Внутри одного `*Button` **запрещены дубли по `callback_data`**: одна стартовая кнопка `START` (на экране итога она же заменяет бывший `NEXT`), разные подписи допустимы только если они ведут в реально разные режимы (например, выбор темы и «Дальше» в `truth`).
  - Навигация игры: в **меню игры** (`*_menu_kb` / экран выбора темы) возврат — в свой раздел (`MainButton.BACK_TO_LOGIC` / `BACK_TO_PROV` / `BACK_TO_IT`), а во **внутренних окнах** (правила, активный раунд, экран после ответа) — локальная кнопка `BACK = ("⬅️ К меню игры", MainCb.<пункт игры>, None)`.
- **`services/ai_client.py`** — единый AI-клиент (**Google AI Studio ➔ OpenRouter ➔ Cohere**):
  - `ask_ai_json(system_prompt, user_prompt, *, temperature=0.8) -> dict` (возвращает JSON + служебное поле `_model`). Обязателен только `AI_API_KEY` (`BACKUP_AI_API_KEY` и `BACKUP2_AI_API_KEY` опциональны).
  - Общие хелперы: `format_model_footer(model_name)`, `pick_seed_word()` (из `SEED_WORDS`), `parse_bool(value)`, `build_exclusion_hint(items, separator="; ")`, `user_pick_prompt(instruction, seed_word)`, `format_attempts_label(attempts)`.
- **`games/common.py`** — общие хелперы игровых хендлеров:
  - `run_with_status(status_message, generate)` — любой вызов ИИ идёт через неё (удаляет «⏳» в `finally`).
  - `load_history(state_data, key)` / `append_history(history, item)` (`HISTORY_LIMIT = 15`).
  - `safe_html_with_code(text)` — **обязателен** для любого текста от LLM в HTML-сообщениях (`prompt_text`, `answer`, `reply`, поля `_save_card`): экранирует `<` / `>` (`age > 18`, `id <> 0`, иначе `TelegramBadRequest: can't parse entities`) и возвращает в теги только **парные** `&lt;code&gt;` / `&lt;/code&gt;`; одиночный тег остаётся экранированным. Локальных `html.escape(...)` для этих полей не пишем.
- **`services/analytics.py`** — `TelegramLogMiddleware` в `LOG_CHAT_ID` (владелец `ADMIN_ID` не логируется). Карточки копилки из IT-игр (`#qa_база`, `#sql_база`) отправляются владельцем в `QA_SAVE_CHAT_ID` (по умолчанию `LOG_CHAT_ID`).

## Правила кода и кнопок
- **Запрещено хардкодить** подписи кнопок, команды и `callback_data` в хендлерах — всё берётся из `MainButton`/`MainCb`, `<Name>Button`/`<Name>Cb` и `BOT_COMMANDS`.
- Подпись кнопки правил во всех играх — `RULES_BUTTON_TEXT` (`"🧭 Правила"`) из `common_keyboards.py`; локальные варианты (`"Правила игры"`, `"📜 Правила игры"`) не пишем.
- Сигналы `*Cb` внутри игры **не должны пересекаться** с пунктами открытия игр в `MainCb`.
- Внутри игры **нельзя вызывать `state.clear()`** — обновляйте только нужные ключи через `state.update_data(...)`, сохраняя историю раундов (`*_history`) и закреплённую тему.
- Стиль: Python 3.12+ (`X | None`, `list[str]`), Ruff (`line-length = 88`), строгая типизация (`mypy`), комментарии и docstrings на русском языке.

## Чеклист: добавить новую игру
1. Создай пакет `games/<name>/` (`__init__.py`, `ai.py`, `keyboards.py`, `handler.py`).
2. В `ai.py`: frozen-dataclass с `model_name: str = ""`, генерация поверх `ask_ai_json` с `pick_seed_word()` и `build_exclusion_hint()`.
3. В `keyboards.py` и `handler.py`: кнопки без дублей из `common_keyboards.py` (правила — `RULES_BUTTON_TEXT`, возврат в раздел — `MainButton.BACK_TO_*`), вызовы ИИ через `run_with_status`, вывод текста LLM через `safe_html_with_code`, история через `load_history`/`append_history`.
4. Зарегистрируй пункт меню в `common_keyboards.py` (`MainCb`, `MainButton`) и роутер/экран в `bot.py`.
5. Напиши тесты в `tests/` (плоские проверки сигналов `set`, парсинг JSON, сценарии FSM) и прогони `python -m ruff check .`, `mypy --exclude tests .` и `pytest`.
