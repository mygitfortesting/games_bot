"""Тесты для игры «Загадки Старца Фура»: клавиатуры, AI и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types
from conftest import FakeMessage as BaseFakeMessage
from conftest import callbacks_of

from common_keyboards import MainCb
from games.fort.ai import (
    FortRound,
    FortVerdict,
    check_fort_attempt,
    generate_fort_riddle,
)
from games.fort.handler import (
    FortStates,
    give_up_fort,
    process_fort_guess,
    rule_fort,
    start_fort,
)
from games.fort.keyboards import (
    FortButton,
    FortCb,
    fort_finished_kb,
    fort_menu_kb,
    fort_rule_kb,
    fort_solving_kb,
)

# ---------------------------------------------------------------------------
# Тестовые моки и фикстуры
# ---------------------------------------------------------------------------


class FakeMessage(BaseFakeMessage):
    """Общий FakeMessage: ответ-превью — этот же объект."""

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        await super().answer(text, reply_markup, **kwargs)
        return self

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        await super().edit_text(text, reply_markup, **kwargs)
        return self


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет types.Message на FakeMessage."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_callback() -> AsyncMock:
    """Создаёт мок CallbackQuery."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    return callback


def make_message(text: str = "") -> AsyncMock:
    """Создаёт мок входящего текстового сообщения."""
    message = AsyncMock(spec=FakeMessage)
    message.text = text
    message.answers = []

    async def answer(t: str, **kwargs: Any) -> FakeMessage:
        message.answers.append(t)
        return message

    message.answer.side_effect = answer
    return message


def make_state(
    initial_data: dict[str, Any] | None = None,
    initial_state: str | None = None,
) -> AsyncMock:
    """Создаёт мок FSMContext с сохранением данных и состояния."""
    state = AsyncMock()
    stored_data = dict(initial_data or {})
    current_state: str | None = initial_state

    async def get_data() -> dict[str, Any]:
        return stored_data

    async def update_data(**kwargs: Any) -> None:
        stored_data.update(kwargs)

    async def get_state() -> str | None:
        return current_state

    async def set_state(s: Any) -> None:
        nonlocal current_state
        current_state = s.state if hasattr(s, "state") else s

    state.get_data.side_effect = get_data
    state.update_data.side_effect = update_data
    state.get_state.side_effect = get_state
    state.set_state.side_effect = set_state
    return state


def make_failing_callback() -> tuple[AsyncMock, dict[str, bool]]:
    """Мок CallbackQuery, у которого статусная плашка фиксирует удаление."""
    state: dict[str, bool] = {"deleted": False}

    async def delete() -> None:
        state["deleted"] = True

    status = FakeMessage()
    status.delete = delete  # type: ignore[method-assign]
    callback = AsyncMock()
    callback.message = FakeMessage()
    callback.message.answer = AsyncMock(return_value=status)
    return callback, state


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур
# ---------------------------------------------------------------------------


def test_fort_keyboards() -> None:
    """Меню ведёт в раздел логики, внутренние окна — в меню игры."""
    assert callbacks_of(fort_menu_kb()) == {
        FortButton.START.cb,
        FortButton.RULES.cb,
        MainCb.MENU_LOGIC_LAB,
    }
    assert callbacks_of(fort_rule_kb()) == {FortCb.START, MainCb.LAB_FORT}
    assert callbacks_of(fort_solving_kb()) == {FortCb.GIVE_UP, MainCb.LAB_FORT}
    assert callbacks_of(fort_finished_kb()) == {FortCb.START, MainCb.LAB_FORT}


def test_fort_button_has_no_duplicate_start_signal() -> None:
    """Внутри FortButton нет двух кнопок с одинаковым сигналом старта."""
    callbacks = [button.cb for button in FortButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(FortButton, "NEXT")


# ---------------------------------------------------------------------------
# 2. Тесты AI-моделей и генерации
# ---------------------------------------------------------------------------


async def test_generate_fort_riddle_success() -> None:
    """Успешная генерация образной загадки Старца Фура."""
    fake_json = {
        "riddle": "Я бегу быстрее ветра, но стою всегда на месте.",
        "answer": "Время. Оно неумолимо течет, но само неподвижно.",
    }
    with patch(
        "games.fort.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        riddle = await generate_fort_riddle()

    assert isinstance(riddle, FortRound)
    assert riddle.riddle == fake_json["riddle"]
    assert riddle.answer == fake_json["answer"]
    mock_ai.assert_awaited_once()


async def test_generate_fort_riddle_retry() -> None:
    """Ретрай при неполной структуре в первой попытке."""
    bad_json = {"invalid": "data"}
    good_json = {
        "riddle": "Я рождаюсь от огня, но боюсь дыхания ветра.",
        "answer": "Тень или дым.",
    }
    with patch(
        "games.fort.ai.ask_ai_json",
        new_callable=AsyncMock,
        side_effect=[bad_json, good_json],
    ) as mock_ai:
        riddle = await generate_fort_riddle()

    assert riddle.riddle == good_json["riddle"]
    assert mock_ai.await_count == 2


@pytest.mark.parametrize(
    ("is_correct", "reply", "expected"),
    [
        (True, "Ключ от башни твой! Ты разгадал тайну времени.", True),
        (False, "Неверно, путник. Подумай ещё раз над метафорой.", False),
    ],
)
async def test_check_fort_attempt_parses_verdict(
    is_correct: bool, reply: str, expected: bool
) -> None:
    """Оценка ответа игрока парсится в FortVerdict без потери разбора."""
    with patch(
        "games.fort.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value={"is_correct": is_correct, "reply": reply},
    ):
        verdict = await check_fort_attempt(
            round_data={"riddle": "r", "answer": "Время"},
            user_guess="ветер",
            attempt_num=1,
        )

    assert isinstance(verdict, FortVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == reply


# ---------------------------------------------------------------------------
# 3. Тесты хендлеров
# ---------------------------------------------------------------------------


async def test_start_fort_handler() -> None:
    """Старт раунда: генерация загадки, сохранение FSM и отправка сообщения."""
    fake_round = FortRound(
        riddle="Я иду за тобой по пятам в ясный день, но исчезаю во тьме.",
        answer="Тень.",
    )
    callback = make_callback()
    state = make_state()

    with patch(
        "games.fort.handler.generate_fort_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_fort(callback, state)

    data = await state.get_data()
    assert data["fort_round"]["riddle"] == fake_round.riddle
    assert data["attempts"] == 0
    assert await state.get_state() == FortStates.solving.state
    assert fake_round.riddle in callback.message.answers[-1]


async def test_give_up_fort_handler() -> None:
    """Сдача: сброс состояния FSM и раскрытие канонического ответа."""
    round_dict = {
        "riddle": "Загадка про тень",
        "answer": "Тень. Она следует за тобой на свету.",
    }
    callback = make_callback()
    state = make_state(
        initial_data={"fort_round": round_dict},
        initial_state=FortStates.solving.state,
    )

    await give_up_fort(callback, state)

    assert await state.get_state() is None
    assert round_dict["answer"] in callback.message.answers[-1]


async def test_process_fort_guess_correct() -> None:
    """Верный ответ: сброс FSM, похвала ведущего и сохранённая разгадка."""
    round_dict = {
        "riddle": "Загадка",
        "answer": "Ответ. Оно неподвижно, но бежит.",
    }
    state = make_state(
        initial_data={"fort_round": round_dict, "attempts": 1},
        initial_state=FortStates.solving.state,
    )
    message = make_message("Тень")
    fake_verdict = FortVerdict(
        is_correct=True,
        reply="Великолепно! Ты получаешь ключ форта.",
    )

    with patch(
        "games.fort.handler.check_fort_attempt",
        new_callable=AsyncMock,
        return_value=fake_verdict,
    ):
        await process_fort_guess(message, state)

    assert await state.get_state() is None
    text = message.answers[-1]
    assert "Попыток: 2" in text
    # Похвала ведущего и каноническая разгадка из FSM идут в одном сообщении.
    assert fake_verdict.reply in text
    assert round_dict["answer"] in text


async def test_process_fort_guess_wrong() -> None:
    """Неверный ответ: попытка увеличивается, состояние FSM активно."""
    round_dict = {"riddle": "Загадка", "answer": "Ответ"}
    state = make_state(
        initial_data={"fort_round": round_dict, "attempts": 0},
        initial_state=FortStates.solving.state,
    )
    message = make_message("Неверно")
    fake_verdict = FortVerdict(is_correct=False, reply="Неверно, путник.")

    with patch(
        "games.fort.handler.check_fort_attempt",
        new_callable=AsyncMock,
        return_value=fake_verdict,
    ):
        await process_fort_guess(message, state)

    assert await state.get_state() == FortStates.solving.state
    data = await state.get_data()
    assert data["attempts"] == 1
    assert "Попытка #1" in message.answers[-1]


async def test_rule_fort_handler() -> None:
    """Показ правил редактирует сообщение."""
    callback = make_callback()

    await rule_fort(callback)

    assert len(callback.message.edits) == 1
    assert "Правила игры «Загадки Старца Фура»" in callback.message.edits[0]


# ---------------------------------------------------------------------------
# 4. Статусная плашка, защита от повторов и подпись модели
# ---------------------------------------------------------------------------


async def test_start_fort_removes_status_when_ai_fails() -> None:
    """Если нейросеть упала, статусная плашка всё равно удаляется (finally)."""
    callback, status = make_failing_callback()
    state = make_state()

    with (
        patch(
            "games.fort.handler.generate_fort_riddle",
            new_callable=AsyncMock,
            side_effect=RuntimeError("all models busy"),
        ),
        pytest.raises(RuntimeError),
    ):
        await start_fort(callback, state)

    assert status["deleted"] is True
    assert await state.get_state() is None


async def test_start_fort_passes_history_and_updates_it() -> None:
    """История ответов уходит в генератор, но при старте раунда не затирается."""
    state = make_state(
        initial_data={"fort_history": ["Тень", "Время"]},
        initial_state=FortStates.solving.state,
    )
    callback = make_callback()
    fake_round = FortRound(riddle="Загадка", answer="Эхо")

    with patch(
        "games.fort.handler.generate_fort_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ) as mock_gen:
        await start_fort(callback, state)

    assert mock_gen.await_args.kwargs["exclude_items"] == ["Тень", "Время"]
    data = await state.get_data()
    assert data["fort_history"] == ["Тень", "Время", "Эхо"]


async def test_fort_history_keeps_last_fifteen_answers() -> None:
    """История обрезается до 15 последних ответов."""
    previous = [f"ответ{i}" for i in range(15)]
    state = make_state(initial_data={"fort_history": previous})
    callback = make_callback()
    fake_round = FortRound(riddle="Загадка", answer="новый")

    with patch(
        "games.fort.handler.generate_fort_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_fort(callback, state)

    data = await state.get_data()
    assert data["fort_history"] == previous[1:] + ["новый"]


async def test_generate_fort_riddle_forbids_repeats_and_is_creative() -> None:
    """Запрет на повтор и temperature=1.0 попадают в запрос генерации."""
    fake_json = {"riddle": "Загадка", "answer": "Эхо"}
    with patch(
        "games.fort.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await generate_fort_riddle(exclude_items=["Тень", "Время"])

    user_prompt = mock_ai.await_args.args[1]
    assert "Тень, Время" in user_prompt
    assert "СТРОГИЙ ЗАПРЕТ" in user_prompt
    assert mock_ai.await_args.kwargs["temperature"] == 1.0


async def test_check_fort_attempt_uses_low_temperature() -> None:
    """Проверка ответа идёт при temperature=0.2 (стабильнее)."""
    fake_json = {"is_correct": False, "reply": "мимо"}
    with patch(
        "games.fort.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await check_fort_attempt(
            round_data={"riddle": "r", "answer": "Время"},
            user_guess="ветер",
            attempt_num=1,
        )

    assert mock_ai.await_args.kwargs["temperature"] == 0.2
