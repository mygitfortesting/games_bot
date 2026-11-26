"""Тесты игры «🧠 Мозгобойня»: клавиатуры, AI-модели и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types
from conftest import FakeMessage as BaseFakeMessage
from conftest import callbacks_of

from common_keyboards import MainCb
from games.mozgoboynya.ai import (
    MozgRound,
    MozgVerdict,
    check_mozg_attempt,
    generate_mozg_round,
)
from games.mozgoboynya.handler import (
    MozgStates,
    give_up_mozg,
    open_mozg,
    process_mozg_guess,
    rule_mozg,
    start_mozg,
)
from games.mozgoboynya.keyboards import (
    MozgButton,
    MozgCb,
    mozg_finished_kb,
    mozg_menu_kb,
    mozg_rule_kb,
    mozg_solving_kb,
)
from services.ai_client import SEED_WORDS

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


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур и стартовых экранов
# ---------------------------------------------------------------------------


def test_mozg_keyboards() -> None:
    """Меню ведёт в раздел логики, раунд и финал — в меню игры."""
    assert callbacks_of(mozg_menu_kb()) == {
        MozgButton.START.cb,
        MozgButton.RULES.cb,
        MainCb.MENU_LOGIC_LAB,
    }
    assert callbacks_of(mozg_rule_kb()) == {MozgCb.START, MainCb.LAB_MOZG}
    assert callbacks_of(mozg_solving_kb()) == {MozgCb.GIVE_UP, MainCb.LAB_MOZG}
    assert callbacks_of(mozg_finished_kb()) == {MozgCb.START, MainCb.LAB_MOZG}


def test_mozg_button_has_no_duplicate_start_signal() -> None:
    """Внутри MozgButton нет двух кнопок с одинаковым сигналом старта."""
    callbacks = [button.cb for button in MozgButton]

    assert len(callbacks) == len(set(callbacks))
    assert not hasattr(MozgButton, "NEXT")


async def test_open_mozg_shows_start_screen() -> None:
    """Открытие из меню: приветствие с меню игры, без генерации вопроса."""
    callback = make_callback()
    state = make_state()

    with patch(
        "games.mozgoboynya.handler.generate_mozg_round",
        new_callable=AsyncMock,
    ) as mock_generate:
        await open_mozg(callback, state)

    mock_generate.assert_not_awaited()
    assert "Мозгобойня" in callback.message.answers[-1]
    assert callback.message.edits == []
    assert await state.get_state() is None


async def test_rule_mozg_handler() -> None:
    """Экран правил описывает форматы, отсутствие подсказок и сдачу."""
    callback = make_callback()

    await rule_mozg(callback)

    rules = callback.message.answers[-1]
    assert "Правила игры «Мозгобойня»" in rules
    for fragment in ("Чёрный ящик", "Что объединяет?", "Логика и эрудиция"):
        assert fragment in rules
    assert "НЕ даёт подсказок" in rules


# ---------------------------------------------------------------------------
# 2. Тесты AI-моделей и генерации
# ---------------------------------------------------------------------------


async def test_generate_mozg_round_success() -> None:
    """Успешный разбор JSON вопроса «Мозгобойни»."""
    fake_json = {
        "category": "📦 Чёрный ящик",
        "question": "В чёрном ящике лежит то, что нельзя ни купить, ни продать.",
        "answer": "Время. Его никак не вернуть и не удержать.",
    }
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        round_data = await generate_mozg_round()

    assert isinstance(round_data, MozgRound)
    assert round_data.category == fake_json["category"]
    assert round_data.question == fake_json["question"]
    assert round_data.answer == fake_json["answer"]
    mock_ai.assert_awaited_once()


async def test_generate_mozg_round_retry() -> None:
    """Ретрай, если первая попытка вернула неполный JSON."""
    bad_json = {"question": "Без ответа"}
    good_json = {
        "category": "💡 Логика и эрудиция",
        "question": "Что объединяет цифру и чувство?",
        "answer": "Семёрка: семь нот, семь цветов радуги и семь пятниц.",
    }
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        side_effect=[bad_json, good_json],
    ) as mock_ai:
        round_data = await generate_mozg_round()

    assert round_data.category == good_json["category"]
    assert mock_ai.await_count == 2


@pytest.mark.parametrize(("is_correct", "expected"), [(True, True), ("false", False)])
async def test_check_mozg_attempt_parses_verdict(
    is_correct: object, expected: bool
) -> None:
    """Флаг is_correct приходит и bool, и строкой — общее правило разбора."""
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value={"is_correct": is_correct, "reply": "Разбор ведущего"},
    ):
        verdict = await check_mozg_attempt(
            round_data={"answer": "Время"},
            user_guess="деньги",
            attempt_num=2,
        )

    assert isinstance(verdict, MozgVerdict)
    assert verdict.is_correct is expected
    assert verdict.reply == "Разбор ведущего"


# ---------------------------------------------------------------------------
# 3. Тесты хендлеров
# ---------------------------------------------------------------------------


async def test_start_mozg_handler() -> None:
    """Старт раунда: вопрос и категория приходят новым сообщением."""
    fake_round = MozgRound(
        category="🔗 Что объединяет?",
        question="Что общего у бутылки, бензина и политика?",
        answer="Пробка.",
    )
    callback = make_callback()
    state = make_state()

    with patch(
        "games.mozgoboynya.handler.generate_mozg_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_mozg(callback, state)

    data = await state.get_data()
    assert data["mozg_round"]["question"] == fake_round.question
    assert data["attempts"] == 0
    assert await state.get_state() == MozgStates.solving.state
    assert fake_round.question in callback.message.answers[-1]
    assert fake_round.category in callback.message.answers[-1]


async def test_give_up_mozg_handler() -> None:
    """Сдача: ответ раскрывается сообщением, FSM сбрасывается."""
    round_dict = {
        "category": "📦 Чёрный ящик",
        "question": "Вопрос",
        "answer": "Пробка. Она держит шипучее и выпускает газы.",
    }
    callback = make_callback()
    state = make_state(
        initial_data={"mozg_round": round_dict, "attempts": 2},
        initial_state=MozgStates.solving.state,
    )

    await give_up_mozg(callback, state)

    assert await state.get_state() is None
    assert round_dict["answer"] in callback.message.answers[-1]


async def test_process_mozg_guess_correct() -> None:
    """Верный ответ: победа, похвала ведущего и сохранённый разбор."""
    round_dict = {
        "category": "c",
        "question": "q",
        "answer": "Время. Его нельзя вернуть.",
    }
    state = make_state(
        initial_data={"mozg_round": round_dict, "attempts": 1},
        initial_state=MozgStates.solving.state,
    )
    message = make_message("время, конечно")
    verdict = MozgVerdict(is_correct=True, reply="Ведущий аплодирует!")

    with patch(
        "games.mozgoboynya.handler.check_mozg_attempt",
        new_callable=AsyncMock,
        return_value=verdict,
    ):
        await process_mozg_guess(message, state)

    assert await state.get_state() is None
    text = message.answers[-1]
    # Похвала ведущего и канонический ответ из FSM идут в одном сообщении.
    assert verdict.reply in text
    assert round_dict["answer"] in text


@pytest.mark.parametrize(
    ("reply", "expected_fragment"),
    [
        ("Пока мимо — попробуй другую версию", "Пока мимо"),
        ("   ", "❌ Неверно, думай дальше"),
    ],
)
async def test_process_mozg_guess_wrong(reply: str, expected_fragment: str) -> None:
    """Неверный ответ: ни капли разгадки, пустой разбор заменяется запасным."""
    round_dict = {"category": "c", "question": "q", "answer": "Секретная разгадка"}
    state = make_state(
        initial_data={"mozg_round": round_dict, "attempts": 0},
        initial_state=MozgStates.solving.state,
    )
    message = make_message("деньги")
    verdict = MozgVerdict(is_correct=False, reply=reply)

    with patch(
        "games.mozgoboynya.handler.check_mozg_attempt",
        new_callable=AsyncMock,
        return_value=verdict,
    ):
        await process_mozg_guess(message, state)

    assert await state.get_state() == MozgStates.solving.state
    data = await state.get_data()
    assert data["attempts"] == 1
    text = message.answers[-1]
    assert expected_fragment in text
    # Главное правило игры: ни одной детали ответа в отказе.
    assert round_dict["answer"] not in text


# ---------------------------------------------------------------------------
# 4. Статусная плашка, защита от повторов и подпись модели
# ---------------------------------------------------------------------------


async def test_start_mozg_removes_status_when_ai_fails() -> None:
    """Если нейросеть упала, плашка «⏳ Готовлю вопрос...» всё равно удаляется."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    status = FakeMessage()
    status_deleted = False

    async def delete() -> None:
        nonlocal status_deleted
        status_deleted = True

    status.delete = delete  # type: ignore[method-assign]
    callback.message.answer = AsyncMock(return_value=status)
    state = make_state()

    with (
        patch(
            "games.mozgoboynya.handler.generate_mozg_round",
            new_callable=AsyncMock,
            side_effect=RuntimeError("all models busy"),
        ),
        pytest.raises(RuntimeError),
    ):
        await start_mozg(callback, state)

    assert status_deleted is True
    assert await state.get_state() is None


async def test_start_mozg_passes_history_and_updates_it() -> None:
    """История уходит в генератор и пополняется без потерь при новом раунде."""
    state = make_state(initial_data={"mozg_history": ["Старый вопрос"]})
    callback = make_callback()
    fake_round = MozgRound(
        category="💡 Логика и эрудиция",
        question="Новый вопрос",
        answer="Ответ",
        model_name="primary/gemini-3.5-flash-lite",
    )

    with patch(
        "games.mozgoboynya.handler.generate_mozg_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ) as mock_gen:
        await start_mozg(callback, state)

    assert mock_gen.await_args.kwargs["exclude_items"] == ["Старый вопрос"]
    data = await state.get_data()
    assert data["mozg_history"] == ["Старый вопрос", "Новый вопрос"]
    # Подпись сработавшей модели выводится в конце сообщения с вопросом.
    assert (
        "🤖 <code>primary/gemini-3.5-flash-lite</code>"
        in (callback.message.answers[-1])
    )


async def test_mozg_history_keeps_last_fifteen_questions() -> None:
    """История обрезается до 15 последних вопросов."""
    previous = [f"вопрос{i}" for i in range(15)]
    state = make_state(initial_data={"mozg_history": previous})
    callback = make_callback()
    fake_round = MozgRound(category="c", question="новый", answer="О")

    with patch(
        "games.mozgoboynya.handler.generate_mozg_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_mozg(callback, state)

    data = await state.get_data()
    assert data["mozg_history"] == previous[1:] + ["новый"]


async def test_open_mozg_keeps_history() -> None:
    """Открытие игры сбрасывает раунд, но не затирает историю вопросов."""
    state = make_state(
        initial_data={"mozg_round": {"question": "q"}, "mozg_history": ["q"]},
        initial_state=MozgStates.solving.state,
    )
    callback = make_callback()

    await open_mozg(callback, state)

    data = await state.get_data()
    assert data["mozg_history"] == ["q"]
    assert data["mozg_round"] is None


async def test_generate_mozg_round_forbids_repeats_and_is_creative() -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    fake_json = {"category": "c", "question": "q", "answer": "a"}
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await generate_mozg_round(exclude_items=["Вопрос про пробку"])

    user_prompt = mock_ai.await_args.args[1]
    assert "Вопрос про пробку" in user_prompt
    assert "СТРОГИЙ ЗАПРЕТ" in user_prompt
    assert any(word in user_prompt for word in SEED_WORDS)
    assert mock_ai.await_args.kwargs["temperature"] == 1.0


async def test_check_mozg_attempt_uses_low_temperature() -> None:
    """Проверка версии идёт при temperature=0.2 (стабильнее)."""
    fake_json = {"is_correct": False, "reply": "мимо"}
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await check_mozg_attempt(
            round_data={"question": "q", "answer": "a"},
            user_guess="попытка",
            attempt_num=1,
        )

    assert mock_ai.await_args.kwargs["temperature"] == 0.2
