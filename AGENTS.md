# AGENTS.md — памятка для AI-агентов

## Зона видимости и скорость работы
- НИКОГДА не сканируй и не читай каталоги `.venv/`, `.git/`, `__pycache__/`, `.idea/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`.
- Для новых задач читай только `AGENTS.md` и те файлы, которые явно упомянуты в запросе; не перечитывай весь проект без необходимости.

Учебный Telegram-бот на **Python 3.12+** и **aiogram 3** («Провокативная лаборатория»).
Игры: «🪞 Эхо-механизм» и «🥷 Тренажёр смелости». Генерация и оценка — через
OpenAI-совместимые API (основной Google AI Studio + резервы OpenRouter и Cohere)
(клиент совместим с OpenAI SDK).

## Архитектура: по фичам, а не по слоям

Каждая игра — самодостаточный пакет `games/<game_name>/`:

```
games/<game_name>/
├── ai.py         # dataclass-модели ответа LLM + system-промпты + функции генерации/оценки
├── keyboards.py  # StrEnum сигналов (*Cb), Enum кнопок (*Button), фабрики клавиатур
└── handler.py    # Router с хендлерами aiogram (callback_query / message)
```

Общие части:

- `bot.py` — точка входа: `Dispatcher`, подключение роутеров игр, главное меню.
- `common_keyboards.py` — общие кнопки (`MainCb`, `MainButton`), хелперы
  `build_menu`, `add_button`, `add_number_buttons`, `ButtonSpec` (Protocol).
- `services/ai_client.py` — **единый AI-клиент** для всего проекта: функция
  `ask_ai_json(system_prompt, user_prompt) -> dict`. Создаёт `AsyncOpenAI` с
  переменными `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`, дважды ретраит запрос и
  вырезает JSON из ответа модели (лишний текст вокруг `{...}` допустим).
  Если основной провайдер (Google AI Studio) недоступен, запрос уходит в резервы
  по цепочке: OpenRouter (`BACKUP_AI_API_KEY`, `BACKUP_AI_BASE_URL`,
  `BACKUP_AI_MODEL`) и затем Cohere (`BACKUP2_AI_API_KEY`,
  `BACKUP2_AI_BASE_URL`, `BACKUP2_AI_MODEL`; по умолчанию
  `https://api.cohere.com/compatibility/v1` и `command-a-03-2025`). Все переменные
  `BACKUP*` опциональны.
  В ответе добавляет служебное поле `_model` (`"провайдер/модель"`).
  Также хранит **общий кортеж `SEED_WORDS`** (слова-ассоциации для творческих
  промптов) и функцию `pick_seed_word() -> str` (возвращает `random.choice(SEED_WORDS)`):
  **все будущие игры берут слова-ассоциации оттуда**, а не держат свои копии.
  Игры **не создают свои клиенты** — только вызывают `ask_ai_json`.
- `services/analytics.py` — **тихая лента событий**: `TelegramLogMiddleware(BaseMiddleware)`
  подключён в `bot.py` через `dp.update.outer_middleware(...)`, распознаёт команду
  (`/start`, `/prov`, `/logic`, `/help`), нажатие кнопки (расшифровка `callback_data`
  в человекочитаемое название, иначе — сам `callback_data`) и текстовый ответ в игре,
  после чего фоново (`asyncio.create_task`) шлёт короткое сообщение в приватный канал
  `LOG_CHAT_ID` через `bot.send_message(..., disable_notification=True)`. Действия
  владельца (`ADMIN_ID`) не логируются. Без `LOG_CHAT_ID` — тихий режим (ничего не
  отправляется). Любые ошибки ленты глотаются и не влияют на бота.

## Правила кнопок и сигналов

- Сигналы (callback_data) — `StrEnum` с суффиксом `*Cb` (`EchoCb`, `CourageCb`, `MainCb`).
  Значения вида `"lab:echo-start"`.
- Кнопки — `Enum` с суффиксом `*Button`, кортеж `(text, cb, style)`, поля `text`,
  `cb`, `style` назначаются в `__init__`.
- Для параметризованных колбэков — фабрика `CallbackData` с `prefix`
  (например `EchoCallback(CallbackData, prefix="echo")`), фильтр в хендлере —
  `EchoCallback.filter()`, упаковка — `.pack()`.
- Клавиатуры собираются только через `build_menu` / `add_button` /
  `add_number_buttons` из `common_keyboards.py`, раскладка задаётся `sizes=(...)`.
- Хендлеры фильтруются по `F.data == EchoCb.START` (простые) или
  `EchoCallback.filter()` (параметризованные).

## Стиль кода

- Линтер и форматтер — **Ruff** (настройки в `pyproject.toml`:
  `E, F, I, UP, B, SIM`, line-length 88, target py312).
  Команды: `ruff check .` и `ruff format .`.
- Строгая типизация: аннотируй все функции и переменные; `from __future__`
  не нужен (Python 3.12), используй современный синтаксис (`X | None`, `list[str]`).
- Комментарии и docstrings — **на русском языке** (проект учебный).
- Название кнопок, тексты и имена роутеров менять без необходимости не нужно.
- **Запрещено хардкодить в локальных переменных модулей текстовые названия кнопок,
  команд и callback-сигналов.** Любые подписи, меню команд и `callback_data` берутся
  только из общих `Enum` (`MainButton`, `MainCb`, `<Name>Button`, `<Name>Cb`) и
  общих констант (`BOT_COMMANDS` в `common_keyboards.py`). Словари вида
  «сигнал → название» руками не пишутся, а собираются из этих `Enum`
  (например `{btn.cb: btn.text for btn in ...}` или через `BOT_COMMANDS`), иначе
  при переименовании кнопки останется рассинхронизированное второе место.
- LLM-ответы парсим в `@dataclass(frozen=True)` модели в `ai.py`; JSON-парсинг
  всегда через `ask_ai_json`, ретраи — цикл `for attempt in range(2)`.

## Чеклист: добавить новую игру

1. Создай пакет `games/<name>/` с `__init__.py`, `ai.py`, `keyboards.py`, `handler.py`.
2. В `ai.py`: dataclass-модель раунда, system-промпт с требованием «СТРОГО JSON»,
   функция `generate_<name>_round()` поверх `ask_ai_json` (с ретраем на 2 попытки).
3. В `keyboards.py`: `<Name>Cb(StrEnum)`, `<Name>Button(Enum)`, при необходимости
   `<Name>Callback(CallbackData, prefix="<name>")`, фабрики клавиатур через
   `build_menu`.
4. В `handler.py`: `<name>_router = Router()`, хендлеры правил/старта/ответа.
5. Добавь пункт меню в `MainCb` + `MainButton` (`common_keyboards.py`) и хендлер
   открытия игры в `bot.py`.
6. Подключи роутер в `bot.py`: `dp.include_router(<name>_router)`.
7. Добавь тесты в `tests/` (клавиатуры, парсинг JSON-модели) и прогони
   `ruff check .` + `pytest`.
