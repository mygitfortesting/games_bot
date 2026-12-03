"""Тесты игры «🐍 Python-тренажёр»: клавиатуры, темы, ответ и копилка."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    assert_history_extended,
    callbacks_of,
    texts_of,
)

import games.python.ai as python_ai
from common_keyboards import ItLevelCallback, MainButton, MainCb
from games.common import IT_LEVEL_KEY, ItLevel, build_level_hint
from games.python import handler as python_handler
from games.python.ai import (
    PYTHON_TASK_TYPES,
    PYTHON_TOPICS,
    PythonTask,
    PythonVerdict,
    generate_python_task,
    verdict_label,
)
from games.python.handler import PythonStates, python_router
from games.python.keyboards import (
    PythonButton,
    PythonCb,
    python_finished_kb,
    python_menu_kb,
    python_solving_kb,
    python_topics_kb,
    saved_button,
)

# Пример задачи и данные раунда в том виде, в каком их сохраняет хендлер.
TASK = PythonTask(
    topic=PYTHON_TOPICS[0],
    task_type=PYTHON_TASK_TYPES[0],
    prompt_text="Напиши функцию unique, сохраняющую порядок",
    answer="<code>def unique(items): return list(dict.fromkeys(items))</code>",
)
ROUND_DATA: dict[str, str] = {
    "topic": PYTHON_TOPICS[1],
    "task_type": PYTHON_TASK_TYPES[1],
    "prompt_text": "Найди баг: def add(x, acc=[]) возрастает между вызовами",
    "answer": "<code>def add(x, acc=None): ...</code> Баг: mutable default.",
    "model_name": "test/model",
}

# Функции модулей, которые подменяются в сценариях.
GENERATE = "games.python.handler.generate_python_task"
CHECK = "games.python.handler.check_python_answer"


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
    """Роутер Python-тренажёра: фильтры ``F.data`` и ``ItLevelCallback`` как в бою."""
    return python_router


# ---------------------------------------------------------------------------
# 1. Модели, сигналы и клавиатуры
# ---------------------------------------------------------------------------


def test_python_topics_cover_all_ten_skills() -> None:
    """Темы тренажёра заданы, уникальны и их десять."""
    assert len(PYTHON_TOPICS) == 10
    assert len(set(PYTHON_TOPICS)) == len(PYTHON_TOPICS)
    assert len(PYTHON_TASK_TYPES) == 3


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(PythonVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(PythonVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(PythonVerdict(False, False, "ok")).startswith("❌")


async def test_generate_python_task_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Ответ LLM превращается в PythonTask, тема и история уходят в промпт."""
    client = fake_ai(
        [
            {
                "topic": PYTHON_TOPICS[0],
                "task_type": PYTHON_TASK_TYPES[0],
                "prompt_text": "Напиши функцию",
                "answer": "<code>def f(): ...</code>",
            }
        ],
        model_name="test/model",
    )
    stub.value("games.python.ai.pick_seed_word", lambda: "мост")
    stub.value("games.python.ai.random.choice", lambda items: items[0])

    task = await generate_python_task(PYTHON_TOPICS[0], exclude_tasks=["старая"])

    call = client.calls[0]
    assert task.prompt_text == "Напиши функцию"
    assert task.task_type == PYTHON_TASK_TYPES[0]
    assert task.model_name == "test/model"
    assert call.temperature == 0.9
    assert PYTHON_TOPICS[0] in call.user_prompt
    assert "старая" in call.user_prompt
    assert "«мост»" in call.user_prompt


def test_python_system_prompts_are_level_neutral() -> None:
    """Системные промпты без "Senior" в роли и запрещают HTML-теги в JSON."""
    for prompt in (
        python_ai.SYSTEM_PYTHON_GEN_PROMPT,
        python_ai.SYSTEM_PYTHON_CHECK_PROMPT,
    ):
        assert "Senior" not in prompt
        assert "<br>" in prompt

    assert "опытный Python-разработчик, QA-инженер" in (
        python_ai.SYSTEM_PYTHON_GEN_PROMPT
    )


async def test_generate_and_check_python_use_level(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Директива уровня уезжает в генерацию задачи, а проверка идёт с 0.2."""
    client = fake_ai(
        [
            {
                "topic": PYTHON_TOPICS[0],
                "task_type": PYTHON_TASK_TYPES[0],
                "prompt_text": "Напиши функцию",
                "answer": "<code>def f(): ...</code>",
            },
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )
    stub.value("games.python.ai.random.choice", lambda items: items[0])

    await generate_python_task(PYTHON_TOPICS[0], level=ItLevel.JUNIOR)
    verdict = await python_ai.check_python_answer(
        task_text="Напиши функцию",
        reference_answer="def f(): ...",
        user_answer="def f(): ...",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt
    assert client.calls[1].temperature == 0.2
    assert verdict.is_correct is True


def test_python_buttons_keep_menu_and_round_signals_apart() -> None:
    """«🐍 Python-тренажёр» открывается сигналом меню, а не стартом раунда."""
    assert MainCb.IT_PYTHON == "it:python"
    assert MainButton.IT_PYTHON.cb == MainCb.IT_PYTHON
    assert PythonButton.START.cb == PythonCb.START != MainCb.IT_PYTHON
    # Возврат в меню игры — строковый сигнал, а не кортеж из MainButton.
    assert PythonButton.BACK.cb == MainCb.IT_PYTHON


def test_python_finished_kb_shows_save_button_only_for_admin() -> None:
    """У игрока кнопки копилки нет, у владельца она помечается как «Сохранено»."""
    assert callbacks_of(python_finished_kb()) == {
        PythonCb.START,
        PythonCb.TOPICS,
        MainCb.IT_PYTHON,
    }
    admin_markup = python_finished_kb(can_save=True, in_topic=True)
    assert callbacks_of(admin_markup) == {
        PythonCb.SAVE,
        PythonCb.NEXT,
        PythonCb.START,
        PythonCb.TOPICS,
        MainCb.IT_PYTHON,
    }
    saved_markup = python_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(python_finished_kb(True))
    assert saved_button(PythonCb.SAVE).text in texts_of(saved_markup)
    assert PythonButton.SAVE.text not in texts_of(saved_markup)


def test_python_solving_kb_adds_next_only_in_topic() -> None:
    """«➡️ Ещё по теме» появляется только в закреплённой теме."""
    assert callbacks_of(python_solving_kb()) == {
        PythonCb.SHOW_ANSWER,
        PythonCb.START,
        MainCb.IT_PYTHON,
    }
    assert PythonCb.NEXT in callbacks_of(python_solving_kb(in_topic=True))


def test_python_topics_kb_and_menu_kb_signals() -> None:
    """Список тем предлагает задачу и возврат, меню — ряд уровней ``python``."""
    assert callbacks_of(python_topics_kb()) == {PythonCb.START, MainCb.IT_PYTHON}

    callbacks = callbacks_of(python_menu_kb())
    assert {
        ItLevelCallback(level=level, scope="python").pack() for level in ItLevel
    } <= callbacks
    assert "✅ 🟡 Middle" in texts_of(python_menu_kb())
    assert MainButton.BACK_TO_IT.cb in callbacks


# ---------------------------------------------------------------------------
# 2. Уровень сложности: меню игры и переключение
# ---------------------------------------------------------------------------


async def test_open_python_shows_level(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Стартовая карточка Python показывает сохранённый уровень сложности."""
    state = fsm_context({IT_LEVEL_KEY: ItLevel.JUNIOR})

    pressed = await event_router.callback(router, MainCb.IT_PYTHON, state)

    assert "🟢 Junior" in pressed.message.answers[-1]


async def test_switch_python_level_saves_and_redraws(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Клик по уровню в меню Python сохраняет его и перерисовывает карточку."""
    state = fsm_context()
    signal = ItLevelCallback(level=ItLevel.SENIOR, scope="python").pack()

    pressed = await event_router.callback(router, signal, state)

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.SENIOR
    assert "🔴 Senior" in pressed.message.edits[-1]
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
    ) -> PythonTask:
        levels.append(level)
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(router, PythonCb.START, state)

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

    pressed = await event_router.callback(router, PythonCb.TOPICS, state)

    data = await state.get_data()
    assert data[python_handler.TOPICS_KEY] == list(PYTHON_TOPICS)
    assert await state.get_state() == PythonStates.choosing_topic.state
    text = pressed.message.answers[-1]
    assert "1. " in text and PYTHON_TOPICS[0] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        python_topics_kb()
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
    ) -> PythonTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, PythonCb.TOPICS, fsm_state)

    message = await event_router.message(router, "3", fsm_state)

    assert asked == [PYTHON_TOPICS[2]]
    data = await fsm_state.get_data()
    assert data[python_handler.PINNED_TOPIC_KEY] == PYTHON_TOPICS[2]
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
    ) -> PythonTask:
        asked.append(topic)
        return TASK

    stub.value(GENERATE, fake_generate)
    await event_router.callback(router, PythonCb.TOPICS, fsm_state)

    message = await event_router.message(router, "99", fsm_state)

    assert asked == []
    assert "Введи номер темы числом" in message.answers[-1]
    assert await fsm_state.get_state() == PythonStates.choosing_topic.state


async def test_ask_task_excludes_previous_tasks(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Раунд передаёт прошлые условия в exclude_tasks и пополняет историю."""
    captured: dict[str, list[str]] = {}

    async def fake_generate(
        topic: str | None = None,
        exclude_tasks: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> PythonTask:
        captured["excluded"] = list(exclude_tasks or [])
        return TASK

    stub.value(GENERATE, fake_generate)
    state = fsm_context(
        {
            python_handler.PINNED_TOPIC_KEY: PYTHON_TOPICS[0],
            python_handler.TASKS_HISTORY_KEY: ["Старая задача про срезы"],
        }
    )

    pressed = await event_router.callback(router, PythonCb.NEXT, state)

    assert captured["excluded"] == ["Старая задача про срезы"]
    await assert_history_extended(
        state,
        python_handler.TASKS_HISTORY_KEY,
        ["Старая задача про срезы"],
        TASK.prompt_text,
    )
    # В закреплённой теме клавиатура ответа предлагает эталон и «Ещё по теме».
    assert callbacks_of(pressed.message.answer_markups[-1]) == {
        PythonCb.SHOW_ANSWER,
        PythonCb.START,
        PythonCb.NEXT,
        MainCb.IT_PYTHON,
    }


# ---------------------------------------------------------------------------
# 4. Проверка ответа, копилка и HTML-безопасность
# ---------------------------------------------------------------------------

# Эталон с символами `<` и `>`: такие сообщения ломали отправку с ``parse_mode``.
TRICKY_REFERENCE = (
    "<code>items = [x for x in data if x > 18]</code> "
    "Разбор: значения x < 0 не попадут в список."
)


@pytest.mark.parametrize(
    ("verdict", "header"),
    [
        pytest.param(PythonVerdict(True, False, "Код верный."), "✅ Верно", id="ok"),
        pytest.param(
            PythonVerdict(False, True, "Есть верные мысли."),
            "🟡 Частично верно",
            id="partial",
        ),
        pytest.param(PythonVerdict(False, False, "Мимо."), "❌ Неверно", id="wrong"),
    ],
)
async def test_process_python_answer_always_shows_reference(
    verdict: PythonVerdict,
    header: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталонный код."""
    stub.async_function(CHECK, result=verdict)
    state = fsm_context(
        {python_handler.ROUND_KEY: ROUND_DATA, IT_LEVEL_KEY: ItLevel.SENIOR},
        PythonStates.answering,
    )

    message = await event_router.message(python_router, "def add(...)", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    assert "📖 <b>Эталон</b>" in text
    assert ROUND_DATA["answer"] in text
    # Эталон уже показан: раунд закрыт, флаг выставлен, разбор сохранён в FSM.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[python_handler.ANSWER_SHOWN_KEY] is True
    assert data[python_handler.REVIEW_KEY] == verdict.reply


async def test_process_python_answer_escapes_reference_html(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Эталон с `<`/`>` экранируется, а парные теги кода остаются."""
    stub.async_function(CHECK, result=PythonVerdict(False, False, "a < b — ошибка"))
    state = fsm_context(
        {python_handler.ROUND_KEY: {**ROUND_DATA, "answer": TRICKY_REFERENCE}},
        PythonStates.answering,
    )

    message = await event_router.message(python_router, "x == 1", state)

    text = message.answers[-1]
    assert "<code>items = [x for x in data if x &gt; 18]</code>" in text
    assert "x &lt; 0" in text
    assert "a &lt; b — ошибка" in text
    assert text.count("<code>") == text.count("</code>")


async def test_ask_task_escapes_prompt_text(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Условие с `<` и `>` экранируется при показе раунда.

    Задача генерируется под пустой FSM: уровень по умолчанию — Middle.
    """
    tricky = PythonTask(
        topic=PYTHON_TOPICS[0],
        task_type=PYTHON_TASK_TYPES[2],
        prompt_text="Что выведет: print([1, 2, 3][1] > 2 and 0 < 1)",
        answer="<code>False</code>",
    )
    stub.async_function(GENERATE, result=tricky)

    pressed = await event_router.callback(router, PythonCb.START, fsm_context())

    text = pressed.message.answers[-1]
    assert "1] &gt; 2 and 0 &lt; 1" in text
    assert "> 2 and 0 <" not in text


async def test_show_reference_escapes_comparison_operators(
    router: Router,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """«📖 Показать эталон» экранирует `<` и `>`, но не теряет `<code>`."""
    round_data = {**ROUND_DATA, "answer": TRICKY_REFERENCE}
    state = fsm_context({python_handler.ROUND_KEY: round_data})

    pressed = await event_router.callback(router, PythonCb.SHOW_ANSWER, state)

    text = pressed.message.answers[-1]
    assert "x &gt; 18" in text
    assert "x &lt; 0" in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        python_finished_kb()
    )


async def test_save_python_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с тегом #python_база и экранированным кодом."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            python_handler.ROUND_KEY: {**ROUND_DATA, "answer": TRICKY_REFERENCE},
            python_handler.REVIEW_KEY: "Не хватило изменяемого аргумента.",
            IT_LEVEL_KEY: ItLevel.SENIOR,
        }
    )

    await python_handler.save_python_card(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    card: str = kwargs["text"]
    assert card.startswith(f"{python_handler.SAVE_CARD_TAG} · {ItLevel.SENIOR.tag}")
    assert ROUND_DATA["prompt_text"] in card
    assert "x &gt; 18" in card
    assert "Разбор ответа ИИ" in card
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(PythonCb.SAVE).text in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_save_python_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await python_handler.save_python_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_python_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await python_handler.save_python_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        python_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )
