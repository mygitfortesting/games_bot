"""Общие сценарии шести IT-тренажёров в одном параметризованном файле.

SQL, Python, Playwright, Linux, Git и AI & LLM устроены одинаково: меню игры
с рядом уровней, нумерованный список тем, ответ в чат с показом эталона и
копилка для владельца. Эти сценарии живут здесь и прогоняются на всех шести
тренажёрах сразу, а в ``test_sql.py`` / ``test_python.py`` /
``test_playwright.py`` / ``test_linux.py`` / ``test_git.py`` /
``test_ai_llm.py`` остаётся только специфика конкретной игры.
"""

import importlib
import inspect
from dataclasses import dataclass
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Router, types
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
    texts_of,
)

from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.common import (
    CARD_SAVED_TEXT,
    IT_LEVEL_DIRECTIVE_RULE,
    IT_LEVEL_KEY,
    ROUND_EXPIRED_TEXT,
    ItLevel,
    build_level_hint,
)
from services.ai_client import NO_HTML_IN_JSON_RULE


@dataclass(frozen=True)
class ItTrainerSpec:
    """Описание одного IT-тренажёра: модули игры, темы, форматы и данные раунда.

    Имена функций и классов берутся из модулей по соглашению: ``<Prefix>`` —
    это ``Sql``, ``Python``, ``Playwright``, ``Linux``, ``Git`` или ``AiLlm``.
    ``topic_callback`` — фабрика выбора темы кнопкой-номером; она есть только
    у SQL, у остальных пятерых тема вводится номером в чат.
    """

    game_id: str
    prefix: str
    scope: str
    ai: ModuleType
    handler: ModuleType
    keyboard: ModuleType
    topics: tuple[str, ...]
    task_types: tuple[str, ...]
    topic_callback: type[CallbackData] | None

    @property
    def cb_class(self) -> type[Any]:
        """Класс сигналов игры (``SqlCb``, ``PythonCb``, ...)."""
        return getattr(self.keyboard, f"{self.prefix}Cb")

    @property
    def states_class(self) -> type[Any]:
        """Группа состояний FSM (``SqlStates``, ``PythonStates``, ...)."""
        return getattr(self.handler, f"{self.prefix}States")

    @property
    def router(self) -> Router:
        """Роутер игры с уже привязанными фильтрами."""
        return getattr(self.handler, f"{self.game_id}_router")

    @property
    def task_model(self) -> type[Any]:
        """Модель задачи раунда (``SqlTask``, ``PythonTask``, ...)."""
        return getattr(self.ai, f"{self.prefix}Task")

    @property
    def verdict_model(self) -> type[Any]:
        """Модель вердикта проверки ответа."""
        return getattr(self.ai, f"{self.prefix}Verdict")

    @property
    def menu_signal(self) -> str:
        """Сигнал открытия экрана игры из меню IT-игр."""
        prefix = "AI_LLM" if self.game_id == "ai_llm" else self.game_id.upper()
        return str(getattr(MainCb, f"IT_{prefix}"))

    @property
    def generate_target(self) -> str:
        """Полный путь генератора задачи, который подменяют сценарии раунда."""
        return f"games.{self.game_id}.handler.generate_{self.game_id}_task"

    @property
    def check_target(self) -> str:
        """Полный путь проверки ответа, которую подменяют сценарии раунда."""
        return f"games.{self.game_id}.handler.check_{self.game_id}_answer"

    @property
    def save_handler(self) -> Any:
        """Хендлер кнопки «💾 В копилку»."""
        return getattr(self.handler, f"save_{self.game_id}_card")

    @property
    def round_data(self) -> dict[str, str]:
        """Данные раунда в том виде, в каком их сохраняет хендлер."""
        return {
            "topic": self.topics[1],
            "task_type": self.task_types[1],
            "prompt_text": f"{self.game_id}: условие раунда для копилки",
            "answer": "<code>эталон раунда</code>",
            "model_name": "test/model",
        }

    @property
    def gen_prompt(self) -> str:
        """Системный промпт генерации задачи этого тренажёра."""
        prefix = "AI_LLM" if self.game_id == "ai_llm" else self.game_id.upper()
        return getattr(self.ai, f"SYSTEM_{prefix}_GEN_PROMPT")

    @property
    def check_prompt(self) -> str:
        """Системный промпт проверки ответа этого тренажёра."""
        prefix = "AI_LLM" if self.game_id == "ai_llm" else self.game_id.upper()
        return getattr(self.ai, f"SYSTEM_{prefix}_CHECK_PROMPT")

    def menu_kb(self) -> InlineKeyboardMarkup:
        """Стартовое меню игры с рядом уровней сложности."""
        builder = getattr(self.keyboard, f"{self.game_id}_menu_kb")
        return builder()

    def topics_kb(self) -> InlineKeyboardMarkup:
        """Клавиатура выбора темы: у SQL — кнопки-номера, у остальных — старт."""
        if self.topic_callback is not None:
            return getattr(self.keyboard, f"{self.game_id}_topics_kb")(len(self.topics))
        return getattr(self.keyboard, f"{self.game_id}_topics_kb")()

    def level_signal(self, level: ItLevel) -> str:
        """Сигнал переключения уровня в меню этой игры."""
        return ItLevelCallback(level=level, scope=self.scope).pack()

    def level_row_callbacks(self) -> set[str]:
        """Все три сигнала ряда «🟢 Junior / 🟡 Middle / 🔴 Senior»."""
        return {self.level_signal(level) for level in ItLevel}

    def sample_task(self) -> Any:
        """Образец задачи, который возвращает подменённый генератор."""
        return self.task_model(
            topic=self.topics[0],
            task_type=self.task_types[0],
            prompt_text=f"{self.game_id}: пример условия задачи",
            answer="<code>пример эталона</code>",
        )

    def make_verdict(self, is_correct: bool, is_partial: bool) -> Any:
        """Вердикт проверки с коротким разбором для сценария ответа."""
        return self.verdict_model(is_correct, is_partial, REFERENCE_REPLY)


def build_spec(game_id: str, prefix: str) -> ItTrainerSpec:
    """Собирает описание тренажёра по байт-коду его пакета ``games.<game_id>``.

    Модули импортируются здесь, а не при импорте самого файла тестов: тогда
    ``fake_ai`` видит уже загруженные ``games/*/ai.py`` и подменяет в них ссылку
    на ``ask_ai_json``. Имена тем и форматов идут по соглашению ``<GAME>_TOPICS``.
    """
    ai = importlib.import_module(f"games.{game_id}.ai")
    handler = importlib.import_module(f"games.{game_id}.handler")
    keyboard = importlib.import_module(f"games.{game_id}.keyboards")
    topics_prefix = "AI_LLM" if game_id == "ai_llm" else game_id.upper()
    scope = getattr(keyboard, "LEVEL_SCOPE", game_id)
    # Кнопки-номера тем есть только у того, кто строит клавиатуру из списка.
    topics_builder = getattr(keyboard, f"{game_id}_topics_kb")
    takes_count = bool(inspect.signature(topics_builder).parameters)
    return ItTrainerSpec(
        game_id=game_id,
        prefix=prefix,
        scope=scope,
        ai=ai,
        handler=handler,
        keyboard=keyboard,
        topics=getattr(ai, f"{topics_prefix}_TOPICS"),
        task_types=getattr(ai, f"{topics_prefix}_TASK_TYPES"),
        topic_callback=(
            getattr(keyboard, f"{prefix}TopicCallback") if takes_count else None
        ),
    )


def verdict_label(trainer: ItTrainerSpec, is_correct: bool, is_partial: bool) -> str:
    """Короткий ярлык вердикта: проверка через ``verdict_label`` самой игры."""
    verdict = trainer.verdict_model(is_correct, is_partial, REFERENCE_REPLY)
    return trainer.ai.verdict_label(verdict)


def sql_spec() -> ItTrainerSpec:
    """Описание «🗄 SQL-тренажёра»: темы выбираются кнопками-номерами."""
    return build_spec("sql", "Sql")


def python_spec() -> ItTrainerSpec:
    """Описание «🐍 Python-тренажёра»."""
    return build_spec("python", "Python")


def playwright_spec() -> ItTrainerSpec:
    """Описание «🎭 Playwright-тренажёра»."""
    return build_spec("playwright", "Playwright")


def linux_spec() -> ItTrainerSpec:
    """Описание «🐧 Linux-тренажёра»."""
    return build_spec("linux", "Linux")


def git_spec() -> ItTrainerSpec:
    """Описание «🌿 Git-тренажёра»."""
    return build_spec("git", "Git")


def ai_llm_spec() -> ItTrainerSpec:
    """Описание «🤖 AI & LLM тренажёра»."""
    return build_spec("ai_llm", "AiLlm")


ALL_SPEC_FACTORIES = (
    pytest.param(sql_spec, id="sql"),
    pytest.param(python_spec, id="python"),
    pytest.param(playwright_spec, id="playwright"),
    pytest.param(linux_spec, id="linux"),
    pytest.param(git_spec, id="git"),
    pytest.param(ai_llm_spec, id="ai_llm"),
)

# Номер темы, который игрок вводит в чат: третий по списку.
CHAT_TOPIC_NUMBER = "3"
CHAT_TOPIC_INDEX = 2
# Номер вне списка тем: такой ввод повторяет подсказку.
BAD_TOPIC_NUMBER = "99"
# Разбор ИИ в сценариях проверки ответа.
REFERENCE_REPLY = "Разбор ответа игроку."

# Вердикты проверки ответа: пара флагов и ожидаемый ярлык в сообщении игроку.
VERDICT_FLAGS = (
    pytest.param((True, False), "✅ Верно", id="ok"),
    pytest.param((False, True), "🟡 Частично верно", id="partial"),
    pytest.param((False, False), "❌ Неверно", id="wrong"),
)


def make_save_callback(user_id: int) -> MagicMock:
    """Мок нажатия «💾 В копилку»: свой бот, сообщение и ответ колбэка."""
    callback: MagicMock = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = user_id
    callback.bot = MagicMock()
    callback.bot.send_message = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.edit_reply_markup = AsyncMock()
    return callback


# ---------------------------------------------------------------------------
# 1. Модели и клавиатуры
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
def test_topics_unique_with_three_task_types(factory: Any) -> None:
    """Темы уникальны и их не меньше десяти, форматов задач ровно три."""
    trainer = factory()

    assert len(trainer.topics) >= 10
    assert len(set(trainer.topics)) == len(trainer.topics)
    assert len(trainer.task_types) == 3


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
def test_verdict_label_distinguishes_states(factory: Any) -> None:
    """Ярлык вердикта зависит от пары флагов: ✅ / 🟡 / ❌."""
    trainer = factory()

    assert verdict_label(trainer, True, False).startswith("✅")
    assert verdict_label(trainer, False, True).startswith("🟡")
    assert verdict_label(trainer, False, False).startswith("❌")


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
def test_menu_kb_marks_current_level(factory: Any) -> None:
    """Меню игры содержит ряд уровней своего экрана и возврат в раздел IT."""
    trainer = factory()
    callbacks = callbacks_of(trainer.menu_kb())
    texts = texts_of(trainer.menu_kb())

    assert trainer.level_row_callbacks() <= callbacks
    assert f"✅ {ItLevel.MIDDLE.label}" in texts
    assert MainButton.BACK_TO_IT.cb in callbacks


# ---------------------------------------------------------------------------
# 2. Уровень сложности: открытие игры и переключение
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_open_game_shows_level(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Стартовая карточка показывает сохранённый уровень сложности."""
    trainer = factory()
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    pressed = await event_router.callback(trainer.router, trainer.menu_signal, state)

    assert ItLevel.JUNIOR.label in pressed.message.answers[-1]


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_switch_level_saves_and_redraws(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Клик по уровню сохраняет его в FSM и перерисовывает карточку с галочкой."""
    trainer = factory()
    state = fsm_context()

    pressed = await event_router.callback(
        trainer.router, trainer.level_signal(ItLevel.SENIOR), state
    )

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.SENIOR
    assert ItLevel.SENIOR.label in pressed.message.edits[-1]
    assert f"✅ {ItLevel.SENIOR.label}" in texts_of(pressed.message.markups[-1])


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
@pytest.mark.parametrize("level", [ItLevel.JUNIOR, ItLevel.SENIOR])
async def test_start_task_passes_saved_level(
    factory: Any,
    level: ItLevel,
    stub: Stubber,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Старт раунда генерирует задачу ровно под сохранённый уровень."""
    trainer = factory()
    received: list[ItLevel | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> Any:
        """Запоминает уровень и отдаёт готовый образец задачи."""
        received.append(level)
        return trainer.sample_task()

    stub.value(trainer.generate_target, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: level})

    pressed = await event_router.callback(trainer.router, trainer.cb_class.START, state)

    assert received == [level]
    assert level.label in pressed.message.answers[-1]


# ---------------------------------------------------------------------------
# 3. Выбор темы: список и ввод номера в чат
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_choose_topic_sends_numbered_list(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список тем."""
    trainer = factory()
    state = fsm_context()

    pressed = await event_router.callback(
        trainer.router, trainer.cb_class.TOPICS, state
    )

    assert (await state.get_data())[trainer.handler.TOPICS_KEY] == list(trainer.topics)
    text = pressed.message.answers[-1]
    assert "1. " in text and trainer.topics[0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        trainer.topics_kb()
    )


# SQL выбирает тему кнопкой-номером, без состояния ``choosing_topic``.
CHAT_TOPIC_SPECS: list[Any] = [
    param for param in ALL_SPEC_FACTORIES if param.values[0] is not sql_spec
]
# Только SQL выбирает тему кнопкой-номером, остальные — номером в чат.
BUTTON_TOPIC_SPECS: list[Any] = [
    param for param in ALL_SPEC_FACTORIES if param.values[0] is sql_spec
]


@pytest.mark.parametrize("factory", BUTTON_TOPIC_SPECS)
async def test_choose_topic_shows_number_buttons(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """SQL выбирает тему кнопкой-номером, без ожидания текста в чате."""
    trainer = factory()
    state = fsm_context()

    pressed = await event_router.callback(
        trainer.router, trainer.cb_class.TOPICS, state
    )

    assert await state.get_state() is None
    assert "Введи номер темы" not in pressed.message.answers[-1]


@pytest.mark.parametrize("factory", CHAT_TOPIC_SPECS)
async def test_choose_topic_awaits_number_in_chat(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Темы вводятся номером в чат: после списка игра ждёт ``choosing_topic``."""
    trainer = factory()
    state = fsm_context()

    pressed = await event_router.callback(
        trainer.router, trainer.cb_class.TOPICS, state
    )

    assert await state.get_state() == trainer.states_class.choosing_topic.state
    assert "Введи номер темы" in pressed.message.answers[-1]


@pytest.mark.parametrize("factory", BUTTON_TOPIC_SPECS)
async def test_topic_button_starts_task_and_pins_topic(
    factory: Any,
    stub: Stubber,
    fsm_state: Any,
    event_router: EventRouter,
) -> None:
    """Нажатие кнопки-номера темы запускает задачу и закрепляет тему."""
    trainer = factory()
    asked: list[str | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> Any:
        """Запоминает тему и отдаёт готовый образец задачи."""
        asked.append(topic)
        return trainer.sample_task()

    assert trainer.topic_callback is not None
    stub.value(trainer.generate_target, fake_generate)
    await event_router.callback(trainer.router, trainer.cb_class.TOPICS, fsm_state)

    chosen = trainer.topics[CHAT_TOPIC_INDEX]
    signal = trainer.topic_callback(index=CHAT_TOPIC_INDEX).pack()

    pressed = await event_router.callback(trainer.router, signal, fsm_state)

    assert asked == [chosen]
    assert (await fsm_state.get_data())[trainer.handler.PINNED_TOPIC_KEY] == chosen
    # Раунд стартовал: пришла карточка задачи, а не подсказка списка тем.
    assert "Напиши свой ответ в чат сообщением" in pressed.message.answers[-1]


@pytest.mark.parametrize("factory", CHAT_TOPIC_SPECS)
async def test_topic_number_starts_task_and_pins_topic(
    factory: Any,
    stub: Stubber,
    fsm_state: Any,
    event_router: EventRouter,
) -> None:
    """Введённый в чат номер темы запускает задачу и закрепляет тему."""
    trainer = factory()
    asked: list[str | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> Any:
        """Запоминает тему и отдаёт готовый образец задачи."""
        asked.append(topic)
        return trainer.sample_task()

    stub.value(trainer.generate_target, fake_generate)
    await event_router.callback(trainer.router, trainer.cb_class.TOPICS, fsm_state)

    message = await event_router.message(trainer.router, CHAT_TOPIC_NUMBER, fsm_state)

    chosen = trainer.topics[CHAT_TOPIC_INDEX]
    assert asked == [chosen]
    assert (await fsm_state.get_data())[trainer.handler.PINNED_TOPIC_KEY] == chosen
    # Раунд запущен: карточка задачи подписана уровнем по умолчанию.
    assert ItLevel.MIDDLE.label in message.answers[-1]


@pytest.mark.parametrize("factory", CHAT_TOPIC_SPECS)
async def test_invalid_topic_number_keeps_choosing(
    factory: Any,
    stub: Stubber,
    fsm_state: Any,
    event_router: EventRouter,
) -> None:
    """Номер вне списка не запускает задачу и просит ввести число ещё раз."""
    trainer = factory()
    asked: list[str | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> Any:
        """Запоминает тему: в этом сценарии она обязана остаться пустой."""
        asked.append(topic)
        return trainer.sample_task()

    stub.value(trainer.generate_target, fake_generate)
    await event_router.callback(trainer.router, trainer.cb_class.TOPICS, fsm_state)

    message = await event_router.message(trainer.router, BAD_TOPIC_NUMBER, fsm_state)

    assert asked == []
    assert "Введи номер темы числом" in message.answers[-1]
    assert await fsm_state.get_state() == trainer.states_class.choosing_topic.state


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
@pytest.mark.parametrize("level", [ItLevel.JUNIOR, ItLevel.SENIOR])
async def test_generate_and_check_pass_level_hint(
    factory: Any,
    level: ItLevel,
    fake_ai: FakeAiInstaller,
) -> None:
    """Уровень уезжает в промпты генерации и проверки, проверка — с 0.2."""
    trainer = factory()
    task_payload = {
        "topic": trainer.topics[0],
        "task_type": trainer.task_types[0],
        "prompt_text": "Условие",
        "answer": "<code>эталон</code>",
    }
    client = fake_ai(
        [task_payload, {"is_correct": True, "is_partial": False, "reply": "ok"}]
    )

    generate = getattr(trainer.ai, f"generate_{trainer.game_id}_task")
    check = getattr(trainer.ai, f"check_{trainer.game_id}_answer")
    await generate(trainer.topics[0], level=level)
    verdict = await check(
        task_text="Условие",
        reference_answer="эталон",
        user_answer="эталон",
        level=level,
    )

    hint = build_level_hint(level)
    assert hint in client.calls[0].user_prompt
    assert hint in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


# ---------------------------------------------------------------------------
# 4. Проверка ответа: вердикт и всегда показанный эталон
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
def test_system_prompts_are_level_neutral(factory: Any) -> None:
    """Описание уровней живёт только в ``ItLevel``: в промптах его нет."""
    trainer = factory()
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (trainer.gen_prompt, trainer.check_prompt):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)
        assert NO_HTML_IN_JSON_RULE in prompt


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
@pytest.mark.parametrize(("flags", "header"), VERDICT_FLAGS)
async def test_process_answer_always_shows_reference(
    factory: Any,
    flags: tuple[bool, bool],
    header: str,
    stub: Stubber,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталон."""
    trainer = factory()
    verdict = trainer.verdict_model(*flags, REFERENCE_REPLY)
    stub.async_function(trainer.check_target, result=verdict)
    state = fsm_context(
        {trainer.handler.ROUND_KEY: trainer.round_data, IT_LEVEL_KEY: ItLevel.SENIOR},
        trainer.states_class.answering,
    )

    message = await event_router.message(trainer.router, "мой ответ", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    assert "📖 <b>Эталон</b>" in text
    assert trainer.round_data["answer"] in text
    # Эталон уже показан: раунд закрыт, разбор сохранён в FSM.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[trainer.handler.ANSWER_SHOWN_KEY] is True
    assert data[trainer.handler.REVIEW_KEY] == verdict.reply


# ---------------------------------------------------------------------------
# 5. Копилка: карточка владельцу и отказы остальным
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_sends_html_card_to_channel(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с тегом ``SAVE_CARD_TAG · {level.tag}``."""
    trainer = factory()
    round_data = trainer.round_data
    review = "Не хватило краевого случая."
    tag = ItLevel.SENIOR.tag
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = make_save_callback(user_id=777)
    state = fsm_context(
        {
            trainer.handler.ROUND_KEY: round_data,
            trainer.handler.REVIEW_KEY: review,
            IT_LEVEL_KEY: ItLevel.SENIOR,
        }
    )

    await trainer.save_handler(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    card: str = kwargs["text"]
    assert card.startswith(f"{trainer.handler.SAVE_CARD_TAG} · {tag}")
    assert round_data["prompt_text"] in card
    assert round_data["answer"] in card
    assert review in card
    assert "Разбор ответа ИИ" in card
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_forbidden_for_player(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    trainer = factory()
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = make_save_callback(user_id=42)

    await trainer.save_handler(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_without_chat_alerts_admin(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    trainer = factory()
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = make_save_callback(user_id=777)

    await trainer.save_handler(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        trainer.handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_twice_does_not_duplicate_card(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Повторный клик «💾 В копилку» / «✅ Сохранено» не дублирует карточку."""
    trainer = factory()
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = make_save_callback(user_id=777)
    state = fsm_context({trainer.handler.ROUND_KEY: trainer.round_data})

    await trainer.save_handler(callback, state)
    await trainer.save_handler(callback, state)

    # Первый клик отправляет карточку, второй — только отвечает «Сохранено».
    callback.bot.send_message.assert_awaited_once()
    assert callback.answer.await_args_list[-1].args == (CARD_SAVED_TEXT,)
    assert (await state.get_data())[trainer.handler.SAVED_KEY] is True


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_without_round_alerts(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Устаревший раунд: владельцу сообщают об этом, карточка не уходит."""
    trainer = factory()
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = make_save_callback(user_id=777)

    await trainer.save_handler(callback, fsm_context({}))

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(ROUND_EXPIRED_TEXT, show_alert=True)


# ---------------------------------------------------------------------------
# 6. HTML-безопасность: `<` / `>` от LLM не ломают разметку
# ---------------------------------------------------------------------------

# Эталон и условие с символами `<` и `>`: раньше такие сообщения роняли отправку
# с TelegramBadRequest: can't parse entities.
TRICKY_REFERENCE = (
    "<code>SELECT * FROM users WHERE age > 18 AND id <> 0;</code> "
    "Разбор: NULL и id < 0 не попадут в выборку."
)
ESCAPED_CODE_OPEN = "<code>SELECT * FROM users WHERE age &gt; 18"
ESCAPED_CODE_CLOSE = "AND id &lt;&gt; 0;"
# Условие задачи с `<` / `>`: раньше такие строки ломали разметку раунда.
TRICKY_PROMPT = "Что вернёт: SELECT * FROM t WHERE a <> 1 AND b > 2?"
ESCAPED_PROMPT = "WHERE a &lt;&gt; 1 AND b &gt; 2?"


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_process_answer_escapes_reference_html(
    factory: Any,
    stub: Stubber,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Эталон с `<` / `>` в ответе на проверку экранируется, теги кода — нет."""
    trainer = factory()
    verdict = trainer.verdict_model(False, False, "Сравнение a < b — ошибка.")
    stub.async_function(trainer.check_target, result=verdict)
    round_data = {**trainer.round_data, "answer": TRICKY_REFERENCE}
    state = fsm_context(
        {trainer.handler.ROUND_KEY: round_data},
        trainer.states_class.answering,
    )

    message = await event_router.message(trainer.router, "мой ответ", state)

    text = message.answers[-1]
    assert "📖 <b>Эталон</b>" in text
    assert ESCAPED_CODE_OPEN in text
    assert ESCAPED_CODE_CLOSE in text
    assert "a &lt; b — ошибка" in text
    assert "<>" not in text
    assert text.count("<code>") == text.count("</code>")


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_ask_task_escapes_prompt_text(
    factory: Any,
    stub: Stubber,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Условие задачи с `<` / `>` экранируется при показе раунда."""
    trainer = factory()
    tricky = trainer.task_model(
        topic=trainer.topics[0],
        task_type=trainer.task_types[2],
        prompt_text=TRICKY_PROMPT,
        answer="<code>SELECT ...</code>",
    )
    stub.async_function(trainer.generate_target, result=tricky)

    pressed = await event_router.callback(
        trainer.router, trainer.cb_class.START, fsm_context()
    )

    text = pressed.message.answers[-1]
    assert ESCAPED_PROMPT in text
    assert "<>" not in text


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_show_reference_escapes_comparison_operators(
    factory: Any,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """«📖 Показать эталон» экранирует `<` и `>`, но не теряет `<code>`."""
    trainer = factory()
    round_data = {**trainer.round_data, "answer": TRICKY_REFERENCE}
    state = fsm_context({trainer.handler.ROUND_KEY: round_data})

    pressed = await event_router.callback(
        trainer.router, trainer.cb_class.SHOW_ANSWER, state
    )

    text = pressed.message.answers[-1]
    assert ESCAPED_CODE_OPEN in text
    assert ESCAPED_CODE_CLOSE in text
    assert "<>" not in text
    assert text.count("<code>") == text.count("</code>")


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_save_card_escapes_html_from_llm(
    factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Карточка копилки экранирует `<` / `>` из эталона и разбора ИИ."""
    trainer = factory()
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = make_save_callback(user_id=777)
    state = fsm_context(
        {
            trainer.handler.ROUND_KEY: {
                **trainer.round_data,
                "answer": TRICKY_REFERENCE,
            },
            trainer.handler.REVIEW_KEY: "Сравнение a < b в ответе неверно.",
        }
    )

    await trainer.save_handler(callback, state)

    card: str = callback.bot.send_message.await_args.kwargs["text"]
    assert ESCAPED_CODE_OPEN in card
    assert ESCAPED_CODE_CLOSE in card
    assert "a &lt; b" in card
    assert "<>" not in card
    assert "<b>Эталон:</b>" in card


# ---------------------------------------------------------------------------
# 7. Плашка «⏳» убирается после любой генерации задачи
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", ALL_SPEC_FACTORIES)
async def test_start_removes_status_plate(
    factory: Any,
    stub: Stubber,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Плашка «⏳» удаляется и при успехе генерации, и при ошибке ИИ."""
    trainer = factory()
    state = fsm_context()
    stub.async_function(trainer.generate_target, result=trainer.sample_task())
    message = FakeMessage()

    await event_router.callback(trainer.router, trainer.cb_class.START, state, message)

    assert message.deleted == 1
    assert message.answers[0]  # статус генерации ушёл игроку
    assert await state.get_state() == trainer.states_class.answering.state

    failed_message = FakeMessage()
    stub.async_function(
        trainer.generate_target, error=RuntimeError("модель недоступна")
    )

    with pytest.raises(RuntimeError):
        await event_router.callback(
            trainer.router, trainer.cb_class.START, fsm_context(), failed_message
        )

    assert failed_message.deleted == 1
