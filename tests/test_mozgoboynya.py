"""Тесты «Мозгобойни»: клавиатуры, генерация вопросов и проверка версий.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: старт раунда, сдача, верный и неверный ответ, история
вопросов и нейтральные отказы без подсказок.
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
from games.mozgoboynya.ai import (
    MozgRound,
    MozgVerdict,
    check_mozg_attempt,
    generate_mozg_round,
)
from games.mozgoboynya.handler import (
    FALLBACK_WRONG_REPLIES,
    MozgStates,
    mozg_router,
)
from games.mozgoboynya.keyboards import (
    MozgButton,
    MozgCb,
    mozg_menu_kb,
    mozg_round_kb,
    mozg_solving_kb,
)
from services.ai_client import SEED_WORDS

# Раунд «Мозгобойни» и ответ модели на генерацию.
ROUND = MozgRound(
    category="📦 Чёрный ящик",
    question="В чёрном ящике то, что нельзя ни купить, ни продать.",
    answer="Время. Его никак не вернуть и не удержать.",
)
ROUND_PAYLOAD: dict[str, Any] = {
    "category": ROUND.category,
    "question": ROUND.question,
    "answer": ROUND.answer,
}
ROUND_DATA: dict[str, Any] = {
    "category": ROUND.category,
    "question": ROUND.question,
    "answer": ROUND.answer,
}

# Функции хендлера, которые подменяются в сценариях FSM.
GENERATE = "games.mozgoboynya.handler.generate_mozg_round"
CHECK = "games.mozgoboynya.handler.check_mozg_attempt"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``F.data``, ``MainCb`` и состояния FSM в бою."""
    return mozg_router


# ---------------------------------------------------------------------------
# 1. Клавиатуры и меню
# ---------------------------------------------------------------------------


def test_mozg_keyboards() -> None:
    """Меню ведёт в раздел логики, раунд и финал — в меню самой игры."""
    assert callbacks_of(mozg_menu_kb()) == {
        MozgButton.START.cb,
        MozgButton.RULES.cb,
        MainCb.MENU_LOGIC_LAB,
    }
    assert callbacks_of(mozg_round_kb()) == {MozgCb.START, MainCb.LAB_MOZG}
    assert callbacks_of(mozg_solving_kb()) == {MozgCb.GIVE_UP, MainCb.LAB_MOZG}


def test_mozg_button_has_no_duplicate_start_signal() -> None:
    """Внутри MozgButton нет двух кнопок с одинаковым сигналом старта."""
    callbacks = [button.cb for button in MozgButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(MozgButton, "NEXT")


# ---------------------------------------------------------------------------
# 2. Генерация и проверка через ИИ
# ---------------------------------------------------------------------------


async def test_generate_mozg_round_success(fake_ai: FakeAiInstaller) -> None:
    """Успешный разбор JSON вопроса «Мозгобойни»."""
    client = fake_ai([ROUND_PAYLOAD])

    round_data = await generate_mozg_round()

    assert isinstance(round_data, MozgRound)
    assert round_data.category == ROUND_PAYLOAD["category"]
    assert round_data.question == ROUND_PAYLOAD["question"]
    assert round_data.answer == ROUND_PAYLOAD["answer"]
    assert len(client.calls) == 1


async def test_generate_mozg_round_retry(fake_ai: FakeAiInstaller) -> None:
    """Ретрай, если первая попытка вернула неполный JSON."""
    good = {**ROUND_PAYLOAD, "category": "💡 Логика и эрудиция"}
    client = fake_ai([{"question": "Без ответа"}, good])

    round_data = await generate_mozg_round()

    assert round_data.category == good["category"]
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    ("is_correct", "expected"),
    [(True, True), ("false", False)],
)
async def test_check_mozg_attempt_parses_verdict(
    is_correct: object,
    expected: bool,
    fake_ai: FakeAiInstaller,
) -> None:
    """Флаг is_correct приходит и bool, и строкой — общее правило разбора."""
    fake_ai([{"is_correct": is_correct, "reply": "Разбор ведущего"}])

    verdict = await check_mozg_attempt(
        round_data=ROUND_DATA, user_guess="деньги", attempt_num=2
    )

    assert isinstance(verdict, MozgVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == "Разбор ведущего"


async def test_generate_mozg_round_forbids_repeats_and_is_creative(
    fake_ai: FakeAiInstaller,
) -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    client = fake_ai([ROUND_PAYLOAD])

    await generate_mozg_round(exclude_items=["Вопрос про пробку"])

    prompt = client.calls[0].user_prompt
    assert "Вопрос про пробку" in prompt
    assert "СТРОГИЙ ЗАПРЕТ" in prompt
    assert any(word in prompt for word in SEED_WORDS)
    assert client.calls[0].temperature == 1.0


async def test_check_mozg_attempt_uses_low_temperature(
    fake_ai: FakeAiInstaller,
) -> None:
    """Проверка версии идёт при temperature=0.2 (стабильнее)."""
    client = fake_ai([{"is_correct": False, "reply": "мимо"}])

    await check_mozg_attempt(round_data=ROUND_DATA, user_guess="попытка", attempt_num=1)

    assert client.calls[0].temperature == 0.2


# ---------------------------------------------------------------------------
# 3. Хендлеры и FSM
# ---------------------------------------------------------------------------


async def test_open_mozg_shows_start_screen(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Открытие из меню: приветствие с меню игры, без генерации вопроса."""
    generate = stub.async_function(GENERATE, result=ROUND)

    pressed = await event_router.callback(router, MainCb.LAB_MOZG, fsm_state)

    generate.assert_not_awaited()
    assert "Мозгобойня" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        mozg_menu_kb()
    )
    assert await fsm_state.get_state() is None


async def test_rule_mozg_handler(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Экран правил описывает форматы, отсутствие подсказок и сдачу."""
    pressed = await event_router.callback(router, MozgCb.RULES, fsm_state)

    rules = pressed.message.answers[-1]
    assert "Правила игры «Мозгобойня»" in rules
    for fragment in ("Чёрный ящик", "Что объединяет?", "Логика и эрудиция"):
        assert fragment in rules
    assert "НЕ даёт подсказок" in rules
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        mozg_round_kb()
    )


async def test_start_mozg_handler(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Старт раунда: вопрос и категория приходят новым сообщением."""
    stub.async_function(GENERATE, result=ROUND)

    pressed = await event_router.callback(router, MozgCb.START, fsm_state)

    data = await fsm_state.get_data()
    assert data["mozg_round"]["question"] == ROUND.question
    assert data["attempts"] == 0
    assert await fsm_state.get_state() == MozgStates.solving.state
    text = pressed.message.answers[-1]
    assert ROUND.question in text
    assert ROUND.category in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        mozg_solving_kb()
    )


async def test_give_up_mozg_handler(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Сдача: ответ раскрывается сообщением, FSM сбрасывается."""
    state = fsm_context({"mozg_round": ROUND_DATA, "attempts": 2}, MozgStates.solving)

    pressed = await event_router.callback(router, MozgCb.GIVE_UP, state)

    assert await state.get_state() is None
    assert ROUND_DATA["answer"] in pressed.message.answers[-1]


async def test_process_mozg_guess_correct(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Верный ответ: победа, похвала ведущего и сохранённый разбор."""
    state = fsm_context({"mozg_round": ROUND_DATA, "attempts": 1}, MozgStates.solving)
    verdict = MozgVerdict(is_correct=True, reply="Ведущий аплодирует!")
    stub.async_function(CHECK, result=verdict)

    message = await event_router.message(router, "время, конечно", state)

    assert await state.get_state() is None
    text = message.answers[-1]
    # Похвала ведущего и канонический ответ из FSM идут в одном сообщении.
    assert verdict.reply in text
    assert ROUND_DATA["answer"] in text


@pytest.mark.parametrize(
    ("reply", "expected_fragment"),
    [
        ("Пока мимо — попробуй другую версию", "Пока мимо"),
        ("   ", FALLBACK_WRONG_REPLIES[0]),
        ("❌ Неверно, думай дальше", "❌ Неверно, думай дальше"),
    ],
)
async def test_process_mozg_guess_wrong(
    reply: str,
    expected_fragment: str,
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Неверный ответ: ни капли разгадки, пустой разбор заменяется запасным."""
    state = fsm_context({"mozg_round": ROUND_DATA, "attempts": 0}, MozgStates.solving)
    verdict = MozgVerdict(is_correct=False, reply=reply)
    stub.async_function(CHECK, result=verdict)

    message = await event_router.message(router, "деньги", state)

    assert await state.get_state() == MozgStates.solving.state
    assert (await state.get_data())["attempts"] == 1
    text = message.answers[-1]
    assert expected_fragment in text
    # Главное правило игры: ни одной детали ответа в отказе.
    assert ROUND_DATA["answer"] not in text
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(mozg_solving_kb())


async def test_guess_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Пустой FSM: состояние снимается, игрок запускает раунд заново."""
    state = fsm_context({}, MozgStates.solving)

    message = await event_router.message(router, "деньги", state)

    assert await state.get_state() is None
    assert "устарел" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(mozg_round_kb())


async def test_give_up_without_round_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Сдача без раунда в FSM: вопрос не раскрывается, меню игры рядом."""
    pressed = await event_router.callback(router, MozgCb.GIVE_UP, fsm_state)

    assert "не найден" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        mozg_round_kb()
    )


# ---------------------------------------------------------------------------
# 4. Статусная плашка, история и подпись модели
# ---------------------------------------------------------------------------


async def test_start_mozg_passes_history_and_updates_it(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """История уходит в генератор и пополняется без потерь при новом раунде."""
    await fsm_state.update_data({"mozg_history": ["Старый вопрос"]})
    fresh = MozgRound(
        category="💡 Логика и эрудиция",
        question="Новый вопрос",
        answer="Ответ",
        model_name="primary/test-model",
    )
    generate = stub.async_function(GENERATE, result=fresh)

    pressed = await event_router.callback(router, MozgCb.START, fsm_state)

    assert generate.await_args is not None
    assert generate.await_args.kwargs["exclude_items"] == ["Старый вопрос"]
    data = await fsm_state.get_data()
    assert data["mozg_history"] == ["Старый вопрос", "Новый вопрос"]
    # Подпись сработавшей модели выводится в конце сообщения с вопросом.
    assert "🤖 <code>primary/test-model</code>" in pressed.message.answers[-1]


async def test_open_mozg_keeps_history(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Открытие игры сбрасывает раунд, но не затирает историю вопросов."""
    await fsm_state.update_data(
        {"mozg_round": {"question": "q"}, "mozg_history": ["q"]}
    )

    await event_router.callback(router, MainCb.LAB_MOZG, fsm_state)

    data = await fsm_state.get_data()
    assert data["mozg_history"] == ["q"]
    assert data["mozg_round"] is None


@pytest.mark.parametrize(
    "generate",
    [
        pytest.param({"result": ROUND}, id="success"),
        pytest.param({"error": RuntimeError("модель недоступна")}, id="ai-error"),
    ],
)
async def test_start_mozg_removes_status_plate(
    generate: dict[str, Any],
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Плашка «⏳» удаляется и при успехе, и при ошибке генерации вопроса."""
    stub.async_function(GENERATE, **generate)
    failed = "error" in generate
    message = FakeMessage()

    if failed:
        with pytest.raises(RuntimeError):
            await event_router.callback(router, MozgCb.START, fsm_state, message)
    else:
        await event_router.callback(router, MozgCb.START, fsm_state, message)

    assert message.deleted == 1
    data = await fsm_state.get_data()
    assert ("mozg_round" in data) is not failed
