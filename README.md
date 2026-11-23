# 🧠 Провокативная лаборатория — учебный Telegram-бот

Учебный проект на **Python 3.12+** и **aiogram 3**: Telegram-бот с психологическими
играми в стиле провокативной терапии (школа Фрэнка Фарелли). Сценарии генерирует
и оценивает LLM через **OpenRouter API** (клиент совместим с OpenAI SDK).

## Игровые режимы

- **🪞 Эхо-механизм** — бот генерирует персонажа и 4 его реплики из разных сфер
  жизни, за которыми скрыт один психологический механизм. Игрок выбирает номер
  варианта-ответа, бот проверяет и показывает разбор.
- **🥷 Тренажёр смелости** — бот даёт реплику «клиента» и игровое ограничение.
  Игрок пишет свой провокативный ответ текстом, а ИИ-супервизор оценивает его
  по трём шкалам (неожиданность, попадание в противоречие, контакт/дозировка).

## Структура проекта

```
study_bot/
├── bot.py                  # точка входа: Dispatcher, главное меню, подключение роутеров
├── common_keyboards.py     # общие кнопки (MainCb, MainButton) и хелперы сборки клавиатур
├── services/
│   └── ai_client.py        # единый AI-клиент: ask_ai_json() поверх OpenRouter
├── games/
│   ├── echo/               # игра «🪞 Эхо-механизм»
│   │   ├── ai.py           # модель EchoRound, промпт, генерация раунда
│   │   ├── keyboards.py    # сигналы, кнопки и клавиатуры игры
│   │   └── handler.py      # Router с хендлерами игры
│   └── courage/            # игра «🥷 Тренажёр смелости»
│       ├── ai.py           # модели CourageRound / CourageFeedback, промпты
│       ├── keyboards.py    # сигналы, кнопки и клавиатуры игры
│       └── handler.py      # Router с хендлерами игры (FSM)
├── tests/                  # pytest-тесты (клавиатуры, парсинг JSON, логика хендлеров)
└── pyproject.toml          # настройки Ruff
```

## Запуск

1. Создайте и активируйте виртуальное окружение:

```powershell
python -m venv .venv
.venv\Scripts\activate
```

2. Установите зависимости:

```powershell
pip install -r requirements.txt
```

3. Создайте файл `.env` в корне проекта:

```env
BOT_TOKEN=токен_вашего_бота_от_BotFather
AI_API_KEY=ключ_OpenRouter
AI_BASE_URL=https://openrouter.ai/api/v1
AI_MODEL=название_модели_например_openai/gpt-4o-mini
```

4. Запустите бота:

```powershell
python bot.py
```

## Тесты и линтер

```powershell
# тесты (без реальных запросов в Telegram и OpenRouter)
pytest

# линтер и форматтер
ruff check .
ruff format .
```

Если `pytest` / `pytest-asyncio` не установлены:

```powershell
pip install pytest pytest-asyncio
```
