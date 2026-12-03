"""Тесты «Адвоката дьявола»: спор на FSM, три раунда и финальный разбор.

Общие моки Telegram, FSM и подмена ИИ-функций живут в ``helpers.py`` и ``conftest.py``;
здесь
только механика игры: ввод тезиса, раунды с ответами игрока, автозавершение
после третьего ответа и досрочный выход по «🏁 Завершить спор».
"""

from typing import Any

import pytest
from aiogram import Router
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeMessage,
    Stubber,
    callbacks_of,
)

from games.devils_advocate.ai import MAX_ROUNDS, DevilCounter, DevilVerdict
from games.devils_advocate.handler import (
    DevilsAdvocateStates,
    devils_advocate_router,
)
from games.devils_advocate.keyboards import (
    DevilButton,
    DevilCb,
    devil_debating_kb,
    devil_finished_kb,
    devil_menu_kb,
    devil_rules_kb,
)

THESIS = "Говорить «нет» коллегам нормально."
COUNTER_PAYLOAD: dict[str, Any] = {
    "counter": "А если «нет» стоит тебе повышения?",
    "weak_point": "Скрытая цена отказа.",
}
VERDICT_PAYLOAD: dict[str, Any] = {
    "strong": "Ты держал позицию без оправданий.",
    "weak": "Во втором раунде звучала эмоция вместо опоры.",
    "strong_reply": "Мне это не подходит, и я готов к последствиям.",
}
MODEL = "primary/test-model"

COUNTER = DevilCounter(**COUNTER_PAYLOAD, model_name=MODEL)
VERDICT = DevilVerdict(**VERDICT_PAYLOAD, model_name=MODEL)

# Функции хендлера, которые подменяются в сценариях.
COUNTER_FN = "games.devils_advocate.handler.generate_devil_counter"
VERDICT_FN = "games.devils_advocate.handler.generate_devil_verdict"


@pytest.fixture
def router() -> Router:
    """Роутер игры: фильтры ``F.data`` и состояния FSM работают как в бою."""
    return devils_advocate_router


def test_devil_inner_screens_return_to_game() -> None:
    """Спор, правила и финал возвращают в меню игры, а не в главное меню."""
    debating = callbacks_of(devil_debating_kb())
    finished = callbacks_of(devil_finished_kb())

    assert debating == {DevilButton.FINISH.cb, DevilButton.BACK.cb}
    assert finished == {DevilButton.BACK.cb, DevilButton.START.cb}
    assert "menu:main" not in debating | finished
    assert DevilButton.BACK.cb == "lab:devil"


def test_devil_menu_points_to_section() -> None:
    """Меню игры: «▶️ Начать», правила и возврат в раздел провокативных игр."""
    assert callbacks_of(devil_menu_kb()) == {
        DevilButton.START.cb,
        DevilButton.RULES.cb,
        "menu:lab",
    }
    assert callbacks_of(devil_rules_kb()) == {
        DevilButton.BACK.cb,
        DevilButton.START.cb,
    }


async def test_start_devil_sends_welcome_and_resets_session(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Вход в игру сбрасывает ключи спора, но не накопительную историю.

    ``state.clear()`` внутри игр запрещён: он стёр бы ``devil_history`` и
    статистику игрока. Сбрасываются только ключи текущей сессии.
    """
    await fsm_state.update_data(
        {
            "devil_thesis": "старый тезис",
            "devil_round_number": 2,
            "devil_user_replies": ["ответ"],
            "devil_history": ["Тезис игрока: старый тезис"],
        }
    )

    pressed = await event_router.callback(router, "lab:devil", fsm_state)

    assert await fsm_state.get_state() is None
    data = await fsm_state.get_data()
    assert data["devil_thesis"] == ""
    assert data["devil_round_number"] == 0
    assert data["devil_user_replies"] == []
    # История спора переживает сброс сессии.
    assert data["devil_history"] == ["Тезис игрока: старый тезис"]
    assert "Адвокат дьявола" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        devil_menu_kb()
    )


async def test_start_round_asks_for_thesis(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """«▶️ Начать»: сбрасывает прошлый спор и ждёт тезис текстом."""
    await fsm_state.update_data(
        {
            "devil_thesis": "старый тезис",
            "devil_round_number": 2,
            "devil_history": ["Тезис игрока: старый тезис"],
        }
    )

    pressed = await event_router.callback(router, DevilCb.START, fsm_state)

    assert await fsm_state.get_state() == (
        DevilsAdvocateStates.waiting_for_thesis.state
    )
    data = await fsm_state.get_data()
    assert data["devil_thesis"] == ""
    assert data["devil_round_number"] == 0
    assert data["devil_history"] == ["Тезис игрока: старый тезис"]
    assert "Напиши свой тезис" in pressed.message.answers[-1]


async def test_rules_clear_state(
    router: Router,
    event_router: EventRouter,
    fsm_state: FSMContext,
) -> None:
    """Правила редактируют сообщение и снимают состояние (его ставит «Начать»)."""
    await fsm_state.set_state(DevilsAdvocateStates.debating)

    pressed = await event_router.callback(router, DevilCb.RULES, fsm_state)

    assert await fsm_state.get_state() is None
    rules = pressed.message.edits[-1]
    assert "Правила" in rules
    assert DevilButton.FINISH.text in rules
    assert callbacks_of(pressed.message.markups[-1]) == callbacks_of(devil_rules_kb())


async def test_thesis_starts_first_round(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Текст в waiting_for_thesis запускает раунд 1 с контр-аргументом."""
    await fsm_state.set_state(DevilsAdvocateStates.waiting_for_thesis)
    counter = stub.async_function(COUNTER_FN, result=COUNTER)

    message = await event_router.message(router, THESIS, fsm_state)

    assert counter.await_args is not None
    data = await fsm_state.get_data()
    assert data["devil_thesis"] == THESIS
    assert data["devil_round_number"] == 1
    assert data["devil_user_replies"] == []
    assert await fsm_state.get_state() == DevilsAdvocateStates.debating.state
    text = message.answers[-1]
    assert "Раунд 1/3" in text
    assert COUNTER_PAYLOAD["weak_point"] in text
    assert COUNTER_PAYLOAD["counter"] in text
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(devil_debating_kb())


async def test_thesis_also_starts_debate_from_menu_start(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Полный путь: «▶️ Начать» → тезис текстом → раунд 1."""
    stub.async_function(COUNTER_FN, result=COUNTER)
    await event_router.callback(router, DevilCb.START, fsm_state)

    message = await event_router.message(router, THESIS, fsm_state)

    assert (await fsm_state.get_data())["devil_thesis"] == THESIS
    assert "Раунд 1/3" in message.answers[-1]


async def test_reply_without_thesis_resets_state(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Ответ в пустом FSM снимает состояние и предлагает начать заново."""
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    counter = stub.async_function(COUNTER_FN, result=COUNTER)

    message = await event_router.message(router, "Ответ", fsm_state)

    counter.assert_not_awaited()
    assert await fsm_state.get_state() is None
    assert "устарел" in message.answers[-1]
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(devil_menu_kb())


async def test_previous_replies_shown_in_rounds(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Раунд 3 показывает предыдущие ответы игрока в блоке «Твои ответы»."""
    await fsm_state.update_data(
        {
            "devil_thesis": THESIS,
            "devil_round_number": 2,
            "devil_history": [f"Тезис игрока: {THESIS}", "Игрок: Первый ответ"],
            "devil_user_replies": ["Первый ответ"],
        }
    )
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    stub.async_function(COUNTER_FN, result=COUNTER)

    message = await event_router.message(router, "Второй ответ", fsm_state)

    text = message.answers[-1]
    assert "Раунд 3/3" in text
    assert "Твои ответы" in text
    assert "1. Первый ответ" in text
    assert "2. Второй ответ" in text
    data = await fsm_state.get_data()
    assert data["devil_user_replies"] == ["Первый ответ", "Второй ответ"]


async def test_three_replies_finish_with_verdict(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Три ответа: раунды 2–3, а после третьего — автозавершение с разбором."""
    await fsm_state.update_data(
        {
            "devil_thesis": THESIS,
            "devil_round_number": 1,
            "devil_history": [f"Тезис игрока: {THESIS}"],
            "devil_user_replies": [],
        }
    )
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    counter = stub.async_function(COUNTER_FN, result=COUNTER)
    verdict = stub.async_function(VERDICT_FN, result=VERDICT)

    await event_router.message(router, "Ответ 1", fsm_state)
    assert (await fsm_state.get_data())["devil_round_number"] == 2

    await event_router.message(router, "Ответ 2", fsm_state)
    assert (await fsm_state.get_data())["devil_round_number"] == 3
    assert await fsm_state.get_state() == DevilsAdvocateStates.debating.state

    final = await event_router.message(router, "Ответ 3", fsm_state)

    assert await fsm_state.get_state() is None
    assert counter.await_count == 2
    verdict.assert_awaited_once()
    assert verdict.await_args is not None
    kwargs = verdict.await_args.kwargs
    assert kwargs["thesis"] == THESIS
    assert "Ответ 3" in "\n".join(kwargs["history"])
    text = final.answers[-1]
    assert "Спор окончен" in text
    assert VERDICT_PAYLOAD["strong"] in text
    assert VERDICT_PAYLOAD["strong_reply"] in text
    assert callbacks_of(final.answer_markups[-1]) == callbacks_of(devil_finished_kb())
    data = await fsm_state.get_data()
    assert data["devil_history"][-1] == "Игрок: Ответ 3"
    assert data["devil_round_number"] == MAX_ROUNDS


async def test_finish_early_verdict(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """«🏁 Завершить спор» даёт финальный разбор до третьего раунда."""
    await fsm_state.update_data(
        {
            "devil_thesis": THESIS,
            "devil_round_number": 2,
            "devil_history": [f"Тезис игрока: {THESIS}", "Адвокат: ход"],
            "devil_user_replies": ["Первый ответ"],
        }
    )
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    verdict = stub.async_function(VERDICT_FN, result=VERDICT)

    pressed = await event_router.callback(router, DevilCb.FINISH, fsm_state)

    verdict.assert_awaited_once()
    assert await fsm_state.get_state() is None
    text = pressed.message.answers[-1]
    assert "Спор окончен" in text
    assert VERDICT_PAYLOAD["strong_reply"] in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        devil_finished_kb()
    )
    assert (await fsm_state.get_data())["devil_round_number"] == MAX_ROUNDS


async def test_finish_without_thesis_asks_to_restart(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Без тезиса в FSM досрочное завершение просит начать заново."""
    verdict = stub.async_function(VERDICT_FN, result=VERDICT)

    pressed = await event_router.callback(router, DevilCb.FINISH, fsm_state)

    verdict.assert_not_awaited()
    assert await fsm_state.get_state() is None
    assert "устарел" in pressed.message.answers[-1]
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        devil_menu_kb()
    )


@pytest.mark.parametrize(
    ("function", "round_number"),
    [
        pytest.param(COUNTER_FN, 1, id="counter"),
        pytest.param(VERDICT_FN, MAX_ROUNDS, id="verdict"),
    ],
)
async def test_status_plate_removed_on_ai_error(
    function: str,
    round_number: int,
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Ошибка ИИ не оставляет висеть плашку «⏳» и снимает состояние спора.

    Проверяются обе ветки спора: контр-аргумент обычного раунда и финальный
    разбор после последнего ответа. Вторая ИИ-функция тоже подменяется — иначе
    тест ушёл бы в реальный клиент.
    """
    await fsm_state.update_data(
        {
            "devil_thesis": THESIS,
            "devil_round_number": round_number,
            "devil_history": [f"Тезис игрока: {THESIS}"],
            "devil_user_replies": [],
        }
    )
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    other = VERDICT_FN if function == COUNTER_FN else COUNTER_FN
    stub.async_function(other, result=COUNTER if other == COUNTER_FN else VERDICT)
    stub.async_function(function, error=RuntimeError("модель недоступна"))
    message = FakeMessage("Ответ")

    with pytest.raises(RuntimeError):
        await event_router.message(router, "Ответ", fsm_state, fake=message)

    assert message.deleted == 1
    assert await fsm_state.get_state() == DevilsAdvocateStates.debating.state


async def test_verdict_escapes_llm_text(
    router: Router,
    event_router: EventRouter,
    stub: Stubber,
    fsm_state: FSMContext,
) -> None:
    """Текст разбора с ``<`` / ``>`` экранируется и не ломает HTML."""
    tricky = "если a < b и id <> 0"
    await fsm_state.update_data(
        {
            "devil_thesis": THESIS,
            "devil_round_number": 2,
            "devil_history": [f"Тезис игрока: {THESIS}"],
            "devil_user_replies": [],
        }
    )
    await fsm_state.set_state(DevilsAdvocateStates.debating)
    stub.async_function(
        VERDICT_FN,
        result=DevilVerdict(
            strong=tricky,
            weak=tricky,
            strong_reply=tricky,
            model_name=MODEL,
        ),
    )

    pressed = await event_router.callback(router, DevilCb.FINISH, fsm_state)

    text = pressed.message.answers[-1]
    assert text.count("a &lt; b и id &lt;&gt; 0") == 3
    assert tricky not in text
