"""Тесты игры «🤖 AI & LLM тренажёр»: клавиатуры, темы, ответ и копилка."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    callbacks_of,
    texts_of,
)

from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.ai_llm import ai as ai_llm_ai
from games.ai_llm import handler as ai_llm_handler
from games.ai_llm.ai import (
    AI_LLM_TASK_TYPES,
    AI_LLM_TOPICS,
    AiLlmTask,
    AiLlmVerdict,
    generate_ai_llm_task,
    verdict_label,
)
from games.ai_llm.handler import AiLlmStates, ai_llm_router
from games.ai_llm.keyboards import (
    LEVEL_SCOPE,
    AiLlmButton,
    AiLlmCb,
    ai_llm_finished_kb,
    ai_llm_menu_kb,
    ai_llm_solving_kb,
    ai_llm_topics_kb,
    saved_button,
)
from games.common import IT_LEVEL_KEY, ItLevel, build_level_hint

# Пример задачи и данные раунда в том виде, в каком их сохраняет хендлер.
TASK = AiLlmTask(
    topic=AI_LLM_TOPICS[0],
    task_type=AI_LLM_TASK_TYPES[0],
    prompt_text="Чем отличаются temperature и top_p?",
    answer="<code>temperature</code> масштабирует логиты, top_p режет хвост.",
)
ROUND_DATA: dict[str, str] = {
    "topic": AI_LLM_TOPICS[1],
    "task_type": AI_LLM_TASK_TYPES[1],
    "prompt_text": "Найди проблему: промпт без JSON-контракта, ответ в прозе",
    "answer": "<code>validate(schema)</code> Ошибка: нет валидации формата.",
    "model_name": "test/model",
}
# Эталон с символами `<` и `>`: такие сообщения ломали отправку с ``parse_mode``.
TRICKY_REFERENCE = "<code>a < b</code> и id <> 0 в выводе модели, age > 18."
# Тот же эталон после ``safe_html_with_code``: код остался, сравнения экранированы.
TRICKY_ESCAPED = "<code>a &lt; b</code> и id &lt;&gt; 0 в выводе модели, age &gt; 18."

# Правило форматирования, которое добавлено в оба системных промпта игры.
FORMAT_RULE = "Не используй Markdown-символы (**, `, #) и HTML-теги (<p>, <br>, <b>)"
FORMAT_CODE_RULE = "для кода используй только тег <code>...</code>"

# Функции модулей, которые подменяются в сценариях.
GENERATE = "games.ai_llm.handler.generate_ai_llm_task"
CHECK = "games.ai_llm.handler.check_ai_llm_answer"


def _make_save_callback(user_id: int) -> MagicMock:
    """Мок нажатия «💾 В копилку»: свой бот, сообщение и ответ колбэка."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = user_id
    callback.bot = MagicMock()
    callback.bot.send_message = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.edit_reply_markup = AsyncMock()
    return callback


@pytest.fixture
def router() -> Router:
    """Роутер AI & LLM тренажёра: фильтры ``F.data`` и ``ItLevelCallback``."""
    return ai_llm_router


# ---------------------------------------------------------------------------
# 1. Модели, сигналы и клавиатуры
# ---------------------------------------------------------------------------


def test_ai_llm_topics_and_formats() -> None:
    """Темы тренажёра заданы, уникальны и их десять; форматов — три."""
    assert len(set(AI_LLM_TOPICS)) == len(AI_LLM_TOPICS)
    assert len(AI_LLM_TASK_TYPES) == 3


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(AiLlmVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(AiLlmVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(AiLlmVerdict(False, False, "ok")).startswith("❌")


async def test_generate_ai_llm_task_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Ответ LLM превращается в AiLlmTask, тема и история уходят в промпт."""
    client = fake_ai(
        [
            {
                "topic": AI_LLM_TOPICS[0],
                "task_type": AI_LLM_TASK_TYPES[0],
                "prompt_text": "Что такое эмбеддинг?",
                "answer": "<code>vector</code>",
            }
        ],
        model_name="test/model",
    )
    stub.value("games.ai_llm.ai.pick_seed_word", lambda: "мост")
    stub.value("games.ai_llm.ai.random.choice", lambda items: items[0])
    stub.value(
        "games.ai_llm.ai.random.choices", lambda population, **_: [population[0]]
    )

    task = await generate_ai_llm_task(AI_LLM_TOPICS[0], exclude_tasks=["старая"])

    call = client.calls[0]
    assert task.prompt_text == "Что такое эмбеддинг?"
    assert task.task_type == AI_LLM_TASK_TYPES[0]
    assert task.model_name == "test/model"
    assert call.temperature == 0.9
    assert AI_LLM_TOPICS[0] in call.user_prompt
    assert "старая" in call.user_prompt
    assert "«мост»" in call.user_prompt
    assert build_level_hint(ItLevel.MIDDLE) in call.user_prompt


def test_ai_llm_system_prompts_forbid_markdown() -> None:
    """Оба промпта запрещают Markdown и HTML в JSON, кроме тега ``<code>``."""
    for prompt in (
        ai_llm_ai.SYSTEM_AI_LLM_GEN_PROMPT,
        ai_llm_ai.SYSTEM_AI_LLM_CHECK_PROMPT,
    ):
        assert FORMAT_RULE in prompt
        assert FORMAT_CODE_RULE in prompt


def test_ai_llm_buttons_keep_menu_and_round_signals_apart() -> None:
    """«🤖 AI & LLM тренажёр» открывается сигналом меню, а не стартом раунда."""
    assert MainCb.IT_AI_LLM == "it:ai-llm"
    assert MainButton.IT_AI_LLM.cb == MainCb.IT_AI_LLM
    assert AiLlmButton.START.cb == AiLlmCb.START != MainCb.IT_AI_LLM
    # Возврат в меню игры — строковый сигнал, а не кортеж из MainButton.
    assert AiLlmButton.BACK.cb == MainCb.IT_AI_LLM


def test_ai_llm_finished_kb_shows_save_button_only_for_admin() -> None:
    """У игрока кнопки копилки нет, у владельца она помечается как «Сохранено»."""
    assert callbacks_of(ai_llm_finished_kb()) == {
        AiLlmCb.START,
        AiLlmCb.TOPICS,
        MainCb.IT_AI_LLM,
    }
    admin_markup = ai_llm_finished_kb(can_save=True, in_topic=True)
    assert callbacks_of(admin_markup) == {
        AiLlmCb.SAVE,
        AiLlmCb.NEXT,
        AiLlmCb.START,
        AiLlmCb.TOPICS,
        MainCb.IT_AI_LLM,
    }
    saved_markup = ai_llm_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(ai_llm_finished_kb(True))
    assert saved_button(AiLlmCb.SAVE).text in texts_of(saved_markup)
    assert AiLlmButton.SAVE.text not in texts_of(saved_markup)


def test_ai_llm_solving_kb_adds_next_only_in_topic() -> None:
    """«➡️ Ещё по теме» появляется только в закреплённой теме."""
    assert callbacks_of(ai_llm_solving_kb()) == {
        AiLlmCb.SHOW_ANSWER,
        AiLlmCb.START,
        MainCb.IT_AI_LLM,
    }
    assert AiLlmCb.NEXT in callbacks_of(ai_llm_solving_kb(in_topic=True))


def test_ai_llm_topics_kb_and_menu_kb_signals() -> None:
    """Список тем предлагает задачу и возврат, меню — ряд уровней ``ai_llm``."""
    assert callbacks_of(ai_llm_topics_kb()) == {
        AiLlmCb.START,
        MainCb.IT_AI_LLM,
    }

    callbacks = callbacks_of(ai_llm_menu_kb())
    assert {
        ItLevelCallback(level=level, scope=LEVEL_SCOPE).pack() for level in ItLevel
    } <= callbacks
    assert "✅ 🟡 Middle" in texts_of(ai_llm_menu_kb())
    assert MainButton.BACK_TO_IT.cb in callbacks
    # В меню игры возврат ведёт в раздел IT-игр, а не в саму игру.
    assert AiLlmButton.BACK.cb not in callbacks


# ---------------------------------------------------------------------------
# 2. Уровень сложности: меню игры и переключение
# ---------------------------------------------------------------------------


async def test_open_ai_llm_shows_level(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Стартовая карточка AI & LLM показывает сохранённый уровень сложности."""
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    pressed = await event_router.callback(router, MainCb.IT_AI_LLM, state)

    assert "🎯 <b>Уровень сложности:</b> 🟢 Junior" in pressed.message.answers[-1]


async def test_switch_ai_llm_level_saves_and_redraws(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Клик по уровню в меню игры сохраняет его и перерисовывает карточку."""
    state = fsm_context()
    signal = ItLevelCallback(level=ItLevel.SENIOR, scope=LEVEL_SCOPE).pack()

    pressed = await event_router.callback(router, signal, state)

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.SENIOR
    assert "<b>Уровень сложности:</b> 🔴 Senior" in pressed.message.edits[-1]
    assert "✅ 🔴 Senior" in texts_of(pressed.message.markups[-1])


async def test_start_task_passes_level_and_shows_it(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Раунд генерирует задачу под сохранённый уровень и подписывает её."""
    levels: list[ItLevel] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> AiLlmTask:
        levels.append(level)
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(router, AiLlmCb.START, state)

    assert levels == [ItLevel.SENIOR]
    assert "🔴 Senior" in pressed.message.answers[-1]


# ---------------------------------------------------------------------------
# 3. Выбор темы и запуск раунда
# ---------------------------------------------------------------------------


async def test_choose_topic_sends_numbered_list(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список и ждёт номер в чате."""
    state = fsm_context()

    pressed = await event_router.callback(router, AiLlmCb.TOPICS, state)

    data = await state.get_data()
    assert data[ai_llm_handler.TOPICS_KEY] == list(AI_LLM_TOPICS)
    assert await state.get_state() == AiLlmStates.choosing_topic.state
    text = pressed.message.answers[-1]
    assert "1. " in text and AI_LLM_TOPICS[0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        ai_llm_topics_kb()
    )


async def test_topic_number_starts_task_and_pins_topic(
    router: Router,
    fsm_state: FSMContext,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Введённый в чат номер темы запускает задачу и закрепляет тему."""
    asked: list[str | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> AiLlmTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, AiLlmCb.TOPICS, fsm_state)

    message = await event_router.message(router, "3", fsm_state)

    assert asked == [AI_LLM_TOPICS[2]]
    data = await fsm_state.get_data()
    assert data[ai_llm_handler.PINNED_TOPIC_KEY] == AI_LLM_TOPICS[2]
    # Раунд запущен: пришла карточка задачи с уровнем и клавиатурой ответа.
    assert "🟡 Middle" in message.answers[-1]


async def test_invalid_topic_number_keeps_choosing(
    router: Router,
    fsm_state: FSMContext,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер вне списка не запускает задачу и повторяет подсказку."""
    asked: list[str | None] = []

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> AiLlmTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, AiLlmCb.TOPICS, fsm_state)

    message = await event_router.message(router, "99", fsm_state)

    assert asked == []
    assert "Введи номер темы числом" in message.answers[-1]
    assert await fsm_state.get_state() == AiLlmStates.choosing_topic.state


# ---------------------------------------------------------------------------
# 4. Проверка ответа, копилка и HTML-безопасность
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("verdict", "header"),
    [
        pytest.param(AiLlmVerdict(True, False, "Ответ верный."), "✅ Верно", id="ok"),
        pytest.param(
            AiLlmVerdict(False, True, "Есть верные мысли."),
            "🟡 Частично верно",
            id="partial",
        ),
        pytest.param(AiLlmVerdict(False, False, "Мимо."), "❌ Неверно", id="wrong"),
    ],
)
async def test_process_ai_llm_answer_always_shows_reference(
    verdict: AiLlmVerdict,
    header: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталон."""
    stub.async_function(CHECK, result=verdict)
    state = fsm_context(
        {ai_llm_handler.ROUND_KEY: ROUND_DATA, IT_LEVEL_KEY: ItLevel.SENIOR},
        AiLlmStates.answering,
    )

    message = await event_router.message(ai_llm_router, "мой ответ", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    assert "📖 <b>Эталон</b>" in text
    assert ROUND_DATA["answer"] in text
    # Эталон уже показан: раунд закрыт, флаг выставлен, разбор сохранён в FSM.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[ai_llm_handler.ANSWER_SHOWN_KEY] is True
    assert data[ai_llm_handler.REVIEW_KEY] == verdict.reply


async def test_process_ai_llm_answer_escapes_reference_html(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Эталон с `<`/`>` экранируется, а парные теги кода остаются."""
    stub.async_function(CHECK, result=AiLlmVerdict(False, False, "x < y — ошибка"))
    state = fsm_context(
        {
            ai_llm_handler.ROUND_KEY: {
                **ROUND_DATA,
                "answer": TRICKY_REFERENCE,
            }
        },
        AiLlmStates.answering,
    )

    message = await event_router.message(ai_llm_router, "мой ответ", state)

    text = message.answers[-1]
    assert TRICKY_ESCAPED in text
    assert "id <> 0" not in text
    assert "age > 18" not in text
    assert "x &lt; y — ошибка" in text
    assert text.count("<code>") == text.count("</code>")


async def test_ask_task_escapes_prompt_text(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Условие с `<` и `>` экранируется при показе раунда."""
    tricky = AiLlmTask(
        topic=AI_LLM_TOPICS[3],
        task_type=AI_LLM_TASK_TYPES[2],
        prompt_text="Что проверять, если модель вернула <json> и a > b?",
        answer="<code>schema.validate()</code>",
    )
    stub.async_function(GENERATE, result=tricky)

    pressed = await event_router.callback(router, AiLlmCb.START, fsm_context())

    text = pressed.message.answers[-1]
    assert "&lt;json&gt; и a &gt; b" in text
    # Тег ``<json>`` не выжил: одиночный тег экранирован целиком.
    assert " вернула <json> и" not in text


async def test_save_ai_llm_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с тегом #ai_llm_база и кодом."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            ai_llm_handler.ROUND_KEY: {
                **ROUND_DATA,
                "answer": TRICKY_REFERENCE,
            },
            ai_llm_handler.REVIEW_KEY: "Не хватило валидации формата.",
            IT_LEVEL_KEY: ItLevel.SENIOR,
        }
    )

    await ai_llm_handler.save_ai_llm_card(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    card: str = kwargs["text"]
    assert card.startswith(f"{ai_llm_handler.SAVE_CARD_TAG} · {ItLevel.SENIOR.tag}")
    assert ROUND_DATA["prompt_text"] in card
    assert TRICKY_ESCAPED in card
    assert "Разбор ответа ИИ" in card
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(AiLlmCb.SAVE).text in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_save_ai_llm_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await ai_llm_handler.save_ai_llm_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_ai_llm_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await ai_llm_handler.save_ai_llm_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        ai_llm_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )
