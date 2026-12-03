"""Тесты «Правды или лжи»: клавиатуры, генерация фактов и логика викторины.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: выбор темы, ответ «Правда/Ложь», кнопка «Дальше»,
история утверждений и подпись сработавшей модели.
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
)

from common_keyboards import MainCb
from games.truth.ai import (
    TOPIC_FOCUS,
    TruthRound,
    _topic_hint,
    generate_truth_round,
)
from games.truth.handler import truth_router
from games.truth.keyboards import (
    TRUTH_TOPICS,
    TruthAnswerCallback,
    TruthButton,
    TruthCb,
    TruthTopicCallback,
    truth_after_answer_keyboard,
    truth_game_keyboard,
    truth_topics_keyboard,
)
from services.ai_client import SEED_WORDS

# Раунд и данные FSM в том же виде, в каком их сохраняет хендлер.
ROUND = TruthRound(
    topic="🎬 Кино",
    statement="Фильм снимался задом наперёд.",
    is_true=True,
    explanation="Режиссёр действительно снял финал первым.",
)
ROUND_DATA: dict[str, Any] = {
    "topic": ROUND.topic,
    "statement": ROUND.statement,
    "is_true": ROUND.is_true,
    "explanation": ROUND.explanation,
}
MODEL = "primary/test-model"

# Функция генерации, которую подменяют сценарии FSM.
GENERATE = "games.truth.handler.generate_truth_round"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``CallbackData``, ``F.data`` и FSM работают как в бою."""
    return truth_router


# ---------------------------------------------------------------------------
# 1. Клавиатуры и темы
# ---------------------------------------------------------------------------


def test_truth_topics_keyboard_structure() -> None:
    """Клавиатура тем — меню игры: сигналы всех тем и выход в логические игры."""
    callbacks = callbacks_of(truth_topics_keyboard())
    expected = {TruthTopicCallback(topic=topic_id).pack() for topic_id in TRUTH_TOPICS}

    assert expected <= callbacks
    assert MainCb.MENU_LOGIC_LAB in callbacks


def test_truth_game_keyboard_structure() -> None:
    """Клавиатура раунда: Правда, Ложь, Сменить тему, меню игры."""
    assert callbacks_of(truth_game_keyboard()) == {
        TruthAnswerCallback(choice=True).pack(),
        TruthAnswerCallback(choice=False).pack(),
        TruthCb.CHOOSE_TOPIC,
        MainCb.MENU_TRUTH,
    }


def test_truth_after_answer_keyboard_structure() -> None:
    """Клавиатура после ответа: Дальше, Сменить тему, меню игры."""
    assert callbacks_of(truth_after_answer_keyboard()) == {
        TruthCb.NEXT,
        TruthCb.CHOOSE_TOPIC,
        MainCb.MENU_TRUTH,
    }


def test_truth_buttons_keep_single_signal_for_choices() -> None:
    """Кнопки ответа упаковывают выбор сами и делят сигнал с фабрикой."""
    assert TruthButton.TRUE.cb == TruthAnswerCallback(choice=True).pack()
    assert TruthButton.FALSE.cb == TruthAnswerCallback(choice=False).pack()


def test_truth_topics_content() -> None:
    """Новые темы добавлены, а «🎲 Случайная тема» из списка убрана."""
    titles = list(TRUTH_TOPICS.values())

    assert len(TRUTH_TOPICS) == 18
    assert "🎲 Случайная тема" not in titles
    assert "random" not in TRUTH_TOPICS

    new_topics = {
        "survival": "🏕 Выживание в дикой природе",
        "sex_relations": "💋 Секс и отношения",
        "body_language": "🎭 Язык тела и ложь",
    }
    assert all(TRUTH_TOPICS[key] == title for key, title in new_topics.items())


def test_topic_hint_for_new_topics() -> None:
    """Новые темы получают уточнение по фокусу в промпте генерации."""
    for topic in (
        "🏕 Выживание в дикой природе",
        "💋 Секс и отношения",
        "🎭 Язык тела и ложь",
    ):
        assert topic in TOPIC_FOCUS
        assert TOPIC_FOCUS[topic] in _topic_hint(topic)

    # Для остальных тем промпт не меняется.
    assert _topic_hint("🎬 Кино") == ""


# ---------------------------------------------------------------------------
# 2. Генерация через ИИ
# ---------------------------------------------------------------------------

ROUND_PAYLOAD: dict[str, Any] = {
    "statement": "Бананы радиоактивны из-за калия-40.",
    "is_true": True,
    "explanation": "В бананах действительно содержится изотоп калий-40.",
}


async def test_generate_truth_round_success(fake_ai: FakeAiInstaller) -> None:
    """Успешная генерация раунда из корректного JSON-ответа."""
    client = fake_ai([ROUND_PAYLOAD])

    round_data = await generate_truth_round("🌍 Наука и мир")

    assert isinstance(round_data, TruthRound)
    assert round_data.topic == "🌍 Наука и мир"
    assert round_data.statement == ROUND_PAYLOAD["statement"]
    assert round_data.is_true is True
    assert round_data.explanation == ROUND_PAYLOAD["explanation"]
    assert len(client.calls) == 1


async def test_generate_truth_round_retry_on_bad_structure(
    fake_ai: FakeAiInstaller,
) -> None:
    """Повторный запрос при неполной структуре JSON в первой попытке."""
    good = {
        "statement": "Эйфелева башня летом растет на 15 см.",
        "is_true": True,
        "explanation": "Тепловое расширение металла увеличивает высоту башни.",
    }
    client = fake_ai([{"statement": "Только одно поле"}, good])

    round_data = await generate_truth_round("🌍 Наука и мир")

    assert round_data.statement == good["statement"]
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    ("is_true", "expected"),
    [(True, True), ("false", False)],
)
async def test_generate_truth_round_parses_flag(
    is_true: object,
    expected: bool,
    fake_ai: FakeAiInstaller,
) -> None:
    """Флаг ``is_true`` приходит и bool, и строкой — общий ``parse_bool``."""
    fake_ai([{**ROUND_PAYLOAD, "is_true": is_true}])

    round_data = await generate_truth_round("🌍 Наука и мир")

    assert round_data.is_true is expected


async def test_generate_truth_round_failure_after_retries(
    fake_ai: FakeAiInstaller,
) -> None:
    """KeyError, если обе попытки завершились битой структурой."""
    fake_ai([{"invalid": "data"}])

    with pytest.raises(KeyError):
        await generate_truth_round("Кино")


async def test_generate_truth_round_forbids_repeats_and_is_creative(
    fake_ai: FakeAiInstaller,
) -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    client = fake_ai([ROUND_PAYLOAD])

    await generate_truth_round("🎬 Кино", exclude_items=["Бананы радиоактивны"])

    prompt = client.calls[0].user_prompt
    assert "Бананы радиоактивны" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert any(word in prompt for word in SEED_WORDS)
    assert client.calls[0].temperature == 1.0


# ---------------------------------------------------------------------------
# 3. Логика хендлеров и FSM
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("choice", "expected"), [(True, "✅"), (False, "❌")])
async def test_check_truth_answer_parses_choice(
    choice: bool,
    expected: str,
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Ответ сравнивается с is_true раунда; серия побед в FSM не пишется."""
    state = fsm_context({"truth_round": ROUND_DATA})

    pressed = await event_router.callback(
        router, TruthAnswerCallback(choice=choice).pack(), state
    )

    data = await state.get_data()
    assert "truth_streak" not in data
    answer_text = pressed.message.answers[-1]
    assert expected in answer_text
    assert ROUND_DATA["explanation"] in answer_text
    assert "Серия побед" not in answer_text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        truth_after_answer_keyboard()
    )


async def test_check_truth_answer_expired_round(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Без данных раунда в FSM выводится сообщение об устаревшем раунде."""
    pressed = await event_router.callback(
        router, TruthAnswerCallback(choice=True).pack(), fsm_state
    )

    assert "Раунд устарел" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        truth_topics_keyboard()
    )


async def test_select_topic_and_start_round(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Выбор темы генерирует раунд, закрепляет тему и отправляет карточку."""
    fresh = TruthRound(
        topic="📖 Русская литература",
        statement="Шерлок Холмс никогда не говорил «Элементарно, Ватсон».",
        is_true=True,
        explanation="Фраза появилась в театральных постановках.",
    )
    stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(
        router, TruthTopicCallback(topic="ru_lit").pack(), fsm_state
    )

    data = await fsm_state.get_data()
    assert data["truth_topic"] == fresh.topic
    assert data["truth_round"]["statement"] == fresh.statement
    assert "truth_streak" not in data
    last_answer = pressed.message.answers[-1]
    assert "Правда или ложь?" in last_answer
    assert fresh.statement in last_answer
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        truth_game_keyboard()
    )


async def test_next_truth_round_passes_history(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Кнопка «Дальше» генерирует факт по сохранённой теме с историей."""
    await fsm_state.update_data({"truth_topic": "🎬 Кино", "truth_history": ["Было"]})
    fresh = TruthRound(topic="🎬 Кино", statement="Будет", is_true=True, explanation="")
    generate = stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(router, TruthCb.NEXT, fsm_state)

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Было"]
    data = await fsm_state.get_data()
    assert data["truth_round"]["statement"] == "Будет"
    assert data["truth_history"] == ["Было", "Будет"]
    assert fresh.statement in pressed.message.answers[-1]


async def test_next_truth_round_without_topic(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Если тема не сохранена в FSM, кнопка «Дальше» предлагает выбрать тему."""
    generate = stub.async_function(GENERATE)

    pressed = await event_router.callback(router, TruthCb.NEXT, fsm_state)

    generate.assert_not_awaited()
    assert len(pressed.message.edits) == 1
    assert "Тема не найдена" in pressed.message.edits[0]
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(
        truth_topics_keyboard()
    )


async def test_change_topic_menu(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Кнопка «Сменить тему» возвращает меню выбора тем."""
    pressed = await event_router.callback(router, TruthCb.CHOOSE_TOPIC, fsm_state)

    assert "Выбери тему викторины:" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        truth_topics_keyboard()
    )


# ---------------------------------------------------------------------------
# 4. Статусная плашка, история и подпись модели
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("from_topic", [True, False])
async def test_truth_removes_status_when_ai_fails(
    from_topic: bool,
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """При сбое нейросети плашка «⏳ Генерирую факт...» всё равно удаляется."""
    data = {} if from_topic else {"truth_topic": "🎬 Кино"}
    state = fsm_context(data)
    stub.async_function(GENERATE, error=RuntimeError("all models busy"))
    message = FakeMessage()

    with pytest.raises(RuntimeError):
        if from_topic:
            await event_router.callback(
                router, TruthTopicCallback(topic="cinema").pack(), state, message
            )
        else:
            await event_router.callback(router, TruthCb.NEXT, state, message)

    assert message.deleted == 1


@pytest.mark.parametrize(
    "start",
    [
        pytest.param(("topic", "cinema"), id="from-topic"),
        pytest.param(("next", ""), id="next-round"),
    ],
)
async def test_truth_status_removed_on_success(
    start: tuple[str, str],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Обе кнопки генерации удаляют плашку «⏳» после успешного факта."""
    stub.async_function(GENERATE, result=ROUND)
    await fsm_state.update_data({"truth_topic": "🎬 Кино"})
    message = FakeMessage()
    action, topic = start

    if action == "topic":
        await event_router.callback(
            router, TruthTopicCallback(topic=topic).pack(), fsm_state, message
        )
    else:
        await event_router.callback(router, TruthCb.NEXT, fsm_state, message)

    assert message.deleted == 1
    assert message.answers[0].startswith("⏳")


async def test_select_topic_passes_history_and_updates_it(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История уходит в генератор, пополняется и не затирается при новом раунде."""
    await fsm_state.update_data({"truth_history": ["Старое утверждение"]})
    fresh = TruthRound(
        topic="🎬 Кино",
        statement="Новое утверждение",
        is_true=True,
        explanation="Пояснение",
        model_name=MODEL,
    )
    generate = stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(
        router, TruthTopicCallback(topic="cinema").pack(), fsm_state
    )

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Старое утверждение"]
    data = await fsm_state.get_data()
    assert data["truth_history"] == ["Старое утверждение", "Новое утверждение"]
    assert f"🤖 <code>{MODEL}</code>" in pressed.message.answers[-1]


async def test_truth_history_keeps_last_fifteen_statements(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История обрезается до 15 последних утверждений."""
    previous = [f"утверждение{index}" for index in range(15)]
    await fsm_state.update_data({"truth_history": previous})
    stub.async_function(
        GENERATE,
        result=TruthRound(
            topic="🎬 Кино", statement="новое", is_true=False, explanation=""
        ),
    )

    await event_router.callback(
        router, TruthTopicCallback(topic="cinema").pack(), fsm_state
    )

    data = await fsm_state.get_data()
    assert data["truth_history"] == previous[1:] + ["новое"]
