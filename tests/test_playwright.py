"""Тесты игры «🎭 Playwright-тренажёр»: клавиатуры, темы, ответ и копилка."""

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

import games.playwright.ai as playwright_ai
from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.common import IT_LEVEL_KEY, ItLevel, build_level_hint
from games.playwright import handler as playwright_handler
from games.playwright.ai import (
    PLAYWRIGHT_TASK_TYPES,
    PLAYWRIGHT_TOPICS,
    PlaywrightTask,
    PlaywrightVerdict,
    generate_playwright_task,
    verdict_label,
)
from games.playwright.handler import PlaywrightStates, playwright_router
from games.playwright.keyboards import (
    PlaywrightButton,
    PlaywrightCb,
    playwright_finished_kb,
    playwright_menu_kb,
    playwright_solving_kb,
    playwright_topics_kb,
    saved_button,
)

# Пример задачи и данные раунда в том виде, в каком их сохраняет хендлер.
TASK = PlaywrightTask(
    topic=PLAYWRIGHT_TOPICS[0],
    task_type=PLAYWRIGHT_TASK_TYPES[0],
    prompt_text="Напиши тест на вход по роли кнопки",
    answer="<code>page.get_by_role('button', name='Войти').click()</code>",
)
ROUND_DATA: dict[str, str] = {
    "topic": PLAYWRIGHT_TOPICS[1],
    "task_type": PLAYWRIGHT_TASK_TYPES[1],
    "prompt_text": "Найди баг: sleep вместо expect",
    "answer": "<code>expect(locator).to_be_visible()</code> Баг: sleep.",
    "model_name": "test/model",
}

# Функции модулей, которые подменяются в сценариях.
GENERATE = "games.playwright.handler.generate_playwright_task"
CHECK = "games.playwright.handler.check_playwright_answer"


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
    """Роутер Playwright-тренажёра: фильтры ``F.data`` и ``ItLevelCallback``."""
    return playwright_router


# ---------------------------------------------------------------------------
# 1. Модели, сигналы и клавиатуры
# ---------------------------------------------------------------------------


def test_playwright_topics_cover_all_ten_skills() -> None:
    """Темы тренажёра заданы, уникальны и их десять; форматов — три."""
    assert len(PLAYWRIGHT_TOPICS) == 10
    assert len(set(PLAYWRIGHT_TOPICS)) == len(PLAYWRIGHT_TOPICS)
    assert len(PLAYWRIGHT_TASK_TYPES) == 3


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(PlaywrightVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(PlaywrightVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(PlaywrightVerdict(False, False, "ok")).startswith("❌")


async def test_generate_playwright_task_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Ответ LLM превращается в PlaywrightTask, тема и история уходят в промпт."""
    client = fake_ai(
        [
            {
                "topic": PLAYWRIGHT_TOPICS[0],
                "task_type": PLAYWRIGHT_TASK_TYPES[0],
                "prompt_text": "Напиши тест",
                "answer": "<code>page.get_by_role('button').click()</code>",
            }
        ],
        model_name="test/model",
    )
    stub.value("games.playwright.ai.pick_seed_word", lambda: "мост")

    task = await generate_playwright_task(
        PLAYWRIGHT_TOPICS[0], exclude_tasks=["старая"]
    )

    call = client.calls[0]
    assert task.prompt_text == "Напиши тест"
    assert task.model_name == "test/model"
    assert call.temperature == 0.9
    assert PLAYWRIGHT_TOPICS[0] in call.user_prompt
    assert "старая" in call.user_prompt
    assert "«мост»" in call.user_prompt


def test_playwright_system_prompts_are_level_neutral() -> None:
    """Системные промпты без "Senior" в роли и запрещают HTML-теги в JSON."""
    for prompt in (
        playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT,
        playwright_ai.SYSTEM_PLAYWRIGHT_CHECK_PROMPT,
    ):
        assert "Senior" not in prompt
        assert "<br>" in prompt

    assert "опытный AQA-инженер (Python + Playwright)" in (
        playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT
    )
    assert "TypeScript" in playwright_ai.SYSTEM_PLAYWRIGHT_GEN_PROMPT


async def test_generate_and_check_playwright_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    client = fake_ai(
        [
            {
                "topic": PLAYWRIGHT_TOPICS[0],
                "task_type": PLAYWRIGHT_TASK_TYPES[0],
                "prompt_text": "Напиши тест",
                "answer": "<code>page.goto('/')</code>",
            },
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )

    await generate_playwright_task(PLAYWRIGHT_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await playwright_ai.check_playwright_answer(
        task_text="Напиши тест",
        reference_answer="page.goto('/')",
        user_answer="page.goto('/')",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


def test_playwright_buttons_keep_menu_and_round_signals_apart() -> None:
    """«🎭 Playwright-тренажёр» открывается сигналом меню, а не стартом раунда."""
    assert MainCb.IT_PLAYWRIGHT == "it:playwright"
    assert MainButton.IT_PLAYWRIGHT.cb == MainCb.IT_PLAYWRIGHT
    assert PlaywrightButton.START.cb == PlaywrightCb.START != MainCb.IT_PLAYWRIGHT
    # Возврат в меню игры — строковый сигнал, а не кортеж из MainButton.
    assert PlaywrightButton.BACK.cb == MainCb.IT_PLAYWRIGHT


def test_playwright_finished_kb_shows_save_button_only_for_admin() -> None:
    """У игрока кнопки копилки нет, у владельца она помечается как «Сохранено»."""
    assert callbacks_of(playwright_finished_kb()) == {
        PlaywrightCb.START,
        PlaywrightCb.TOPICS,
        MainCb.IT_PLAYWRIGHT,
    }
    admin_markup = playwright_finished_kb(can_save=True, in_topic=True)
    assert callbacks_of(admin_markup) == {
        PlaywrightCb.SAVE,
        PlaywrightCb.NEXT,
        PlaywrightCb.START,
        PlaywrightCb.TOPICS,
        MainCb.IT_PLAYWRIGHT,
    }
    saved_markup = playwright_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(playwright_finished_kb(True))
    assert saved_button(PlaywrightCb.SAVE).text in texts_of(saved_markup)
    assert PlaywrightButton.SAVE.text not in texts_of(saved_markup)


def test_playwright_solving_kb_adds_next_only_in_topic() -> None:
    """«➡️ Ещё по теме» появляется только в закреплённой теме."""
    assert callbacks_of(playwright_solving_kb()) == {
        PlaywrightCb.SHOW_ANSWER,
        PlaywrightCb.START,
        MainCb.IT_PLAYWRIGHT,
    }
    assert PlaywrightCb.NEXT in callbacks_of(playwright_solving_kb(in_topic=True))


def test_playwright_topics_kb_and_menu_kb_signals() -> None:
    """Список тем предлагает задачу и возврат, меню — ряд уровней ``playwright``."""
    assert callbacks_of(playwright_topics_kb()) == {
        PlaywrightCb.START,
        MainCb.IT_PLAYWRIGHT,
    }

    callbacks = callbacks_of(playwright_menu_kb())
    assert {
        ItLevelCallback(level=level, scope="playwright").pack() for level in ItLevel
    } <= callbacks
    assert "✅ 🟡 Middle" in texts_of(playwright_menu_kb())
    assert MainButton.BACK_TO_IT.cb in callbacks


# ---------------------------------------------------------------------------
# 2. Уровень сложности: меню игры и переключение
# ---------------------------------------------------------------------------


async def test_open_playwright_shows_level(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Стартовая карточка Playwright показывает сохранённый уровень сложности."""
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    pressed = await event_router.callback(router, MainCb.IT_PLAYWRIGHT, state)

    assert "🎯 <b>Уровень сложности:</b> 🟢 Junior" in pressed.message.answers[-1]


async def test_switch_playwright_level_saves_and_redraws(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Клик по уровню в меню Playwright сохраняет его и перерисовывает карточку."""
    state = fsm_context()
    signal = ItLevelCallback(level=ItLevel.SENIOR, scope="playwright").pack()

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
    ) -> PlaywrightTask:
        levels.append(level)
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(router, PlaywrightCb.START, state)

    assert levels == [ItLevel.SENIOR]
    assert "🎯 🔴 Senior" in pressed.message.answers[-1]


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

    pressed = await event_router.callback(router, PlaywrightCb.TOPICS, state)

    data = await state.get_data()
    assert data[playwright_handler.TOPICS_KEY] == list(PLAYWRIGHT_TOPICS)
    assert await state.get_state() == PlaywrightStates.choosing_topic.state
    text = pressed.message.answers[-1]
    assert "1. " in text and PLAYWRIGHT_TOPICS[0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        playwright_topics_kb()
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
    ) -> PlaywrightTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, PlaywrightCb.TOPICS, fsm_state)

    message = await event_router.message(router, "3", fsm_state)

    assert asked == [PLAYWRIGHT_TOPICS[2]]
    data = await fsm_state.get_data()
    assert data[playwright_handler.PINNED_TOPIC_KEY] == PLAYWRIGHT_TOPICS[2]
    # Раунд запущен: пришла карточка задачи с уровнем и клавиатурой ответа.
    assert "🎯 🟡 Middle" in message.answers[-1]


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
    ) -> PlaywrightTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, PlaywrightCb.TOPICS, fsm_state)

    message = await event_router.message(router, "99", fsm_state)

    assert asked == []
    assert "Введи номер темы числом" in message.answers[-1]
    assert await fsm_state.get_state() == PlaywrightStates.choosing_topic.state


# ---------------------------------------------------------------------------
# 4. Проверка ответа, копилка и HTML-безопасность
# ---------------------------------------------------------------------------

# Эталон с символами `<` и `>`: такие сообщения ломали отправку с ``parse_mode``.
# ``<y'`` не парный к ``<code>``: оба символа обязаны остаться экранированными.
TRICKY_REFERENCE = (
    "<code>if items_count > 0: expect(url).to_match(r'/x<y')</code> "
    "Разбор: x < 0 не пройдёт проверку."
)


@pytest.mark.parametrize(
    ("verdict", "header"),
    [
        pytest.param(
            PlaywrightVerdict(True, False, "Тест верный."), "✅ Верно", id="ok"
        ),
        pytest.param(
            PlaywrightVerdict(False, True, "Есть верные мысли."),
            "🟡 Частично верно",
            id="partial",
        ),
        pytest.param(
            PlaywrightVerdict(False, False, "Мимо."), "❌ Неверно", id="wrong"
        ),
    ],
)
async def test_process_playwright_answer_always_shows_reference(
    verdict: PlaywrightVerdict,
    header: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталонный код."""
    stub.async_function(CHECK, result=verdict)
    state = fsm_context(
        {playwright_handler.ROUND_KEY: ROUND_DATA, IT_LEVEL_KEY: ItLevel.SENIOR},
        PlaywrightStates.answering,
    )

    message = await event_router.message(playwright_router, "expect(...)", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    assert "📖 <b>Эталон</b>" in text
    assert ROUND_DATA["answer"] in text
    # Эталон уже показан: раунд закрыт, флаг выставлен, разбор сохранён в FSM.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[playwright_handler.ANSWER_SHOWN_KEY] is True
    assert data[playwright_handler.REVIEW_KEY] == verdict.reply


async def test_process_playwright_answer_escapes_reference_html(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Эталон с `<`/`>` экранируется, а парные теги кода остаются."""
    stub.async_function(CHECK, result=PlaywrightVerdict(False, False, "x < y — ошибка"))
    state = fsm_context(
        {
            playwright_handler.ROUND_KEY: {
                **ROUND_DATA,
                "answer": TRICKY_REFERENCE,
            }
        },
        PlaywrightStates.answering,
    )

    message = await event_router.message(playwright_router, "x == 1", state)

    text = message.answers[-1]
    assert "<code>if items_count &gt; 0:" in text
    assert "x &lt; 0" in text
    assert "x &lt; y — ошибка" in text
    assert text.count("<code>") == text.count("</code>")


async def test_ask_task_escapes_prompt_text(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Условие с `<` и `>` экранируется при показе раунда."""
    tricky = PlaywrightTask(
        topic=PLAYWRIGHT_TOPICS[0],
        task_type=PLAYWRIGHT_TASK_TYPES[2],
        prompt_text="Что произойдёт: if count > 2 and x < 1?",
        answer="<code>TimeoutError</code>",
    )
    stub.async_function(GENERATE, result=tricky)

    pressed = await event_router.callback(router, PlaywrightCb.START, fsm_context())

    text = pressed.message.answers[-1]
    assert "count &gt; 2 and x &lt; 1" in text
    assert "> 2 and x <" not in text


async def test_save_playwright_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с тегом #playwright_база и кодом."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            playwright_handler.ROUND_KEY: {
                **ROUND_DATA,
                "answer": TRICKY_REFERENCE,
            },
            playwright_handler.REVIEW_KEY: "Не хватило веб-ассерта expect.",
            IT_LEVEL_KEY: ItLevel.SENIOR,
        }
    )

    await playwright_handler.save_playwright_card(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    card: str = kwargs["text"]
    assert card.startswith(f"{playwright_handler.SAVE_CARD_TAG} · {ItLevel.SENIOR.tag}")
    assert ROUND_DATA["prompt_text"] in card
    assert "items_count &gt; 0" in card
    assert "Разбор ответа ИИ" in card
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(PlaywrightCb.SAVE).text in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_save_playwright_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await playwright_handler.save_playwright_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_playwright_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await playwright_handler.save_playwright_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        playwright_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )
