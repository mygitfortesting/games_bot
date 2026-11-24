"""Тесты для игры «🕵️ Детективная логика»: клавиатуры, AI и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types

from common_keyboards import MainCb
from games.riddle.ai import (
    RiddleRound,
    RiddleVerdict,
    _parse_bool,
    check_riddle_attempt,
    generate_riddle,
)
from games.riddle.handler import (
    RiddleStates,
    give_up_riddle,
    process_riddle_guess,
    rule_riddle,
    start_riddle,
)
from games.riddle.keyboards import (
    RiddleCb,
    riddle_finished_kb,
    riddle_menu_kb,
    riddle_rule_kb,
    riddle_solving_kb,
)
from services.ai_client import SEED_WORDS

# ---------------------------------------------------------------------------
# Тестовые моки и фикстуры
# ---------------------------------------------------------------------------


class FakeMessage:
    """Фейковый объект Message для тестов без сетевых вызовов."""

    def __init__(self) -> None:
        self.answers: list[str] = []
        self.edits: list[str] = []

    async def answer(self, text: str, **kwargs: Any) -> "FakeMessage":
        self.answers.append(text)
        return self

    async def edit_text(self, text: str, **kwargs: Any) -> "FakeMessage":
        self.edits.append(text)
        return self

    async def delete(self) -> None:
        pass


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


def get_callback_data(markup: types.InlineKeyboardMarkup) -> list[str]:
    """Извлекает список всех callback_data из клавиатуры."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур
# ---------------------------------------------------------------------------


def test_riddle_menu_kb() -> None:
    """Клавиатура меню: старт, правила и главное меню."""
    markup = riddle_menu_kb()
    callbacks = get_callback_data(markup)
    assert callbacks == [RiddleCb.START, RiddleCb.RULES, MainCb.MENU_MAIN]
    assert len(markup.inline_keyboard) == 2


def test_riddle_rule_kb() -> None:
    """Клавиатура экрана правил: старт и главное меню."""
    markup = riddle_rule_kb()
    callbacks = get_callback_data(markup)
    assert callbacks == [RiddleCb.START, MainCb.MENU_MAIN]
    assert len(markup.inline_keyboard) == 2


def test_riddle_solving_kb() -> None:
    """Клавиатура во время разгадывания: сдаться и главное меню."""
    markup = riddle_solving_kb()
    callbacks = get_callback_data(markup)
    assert callbacks == [RiddleCb.GIVE_UP, MainCb.MENU_MAIN]
    assert len(markup.inline_keyboard) == 2


def test_riddle_finished_kb() -> None:
    """Клавиатура завершения: следующее дело и главное меню."""
    markup = riddle_finished_kb()
    callbacks = get_callback_data(markup)
    assert callbacks == [RiddleCb.START, MainCb.MENU_MAIN]
    assert len(markup.inline_keyboard) == 2


# ---------------------------------------------------------------------------
# 2. Тесты AI-моделей и генерации
# ---------------------------------------------------------------------------


def test_parse_bool() -> None:
    """Проверка преобразования значений в bool."""
    assert _parse_bool(True) is True
    assert _parse_bool(False) is False
    assert _parse_bool("True") is True
    assert _parse_bool("1") is True
    assert _parse_bool("да") is True
    assert _parse_bool("False") is False
    assert _parse_bool("0") is False


async def test_generate_riddle_success() -> None:
    """Успешная генерация детективной загадки."""
    fake_json = {
        "title": "Дело о мокром зонте",
        "question": "Почему зонт был сухим внутри сейфа?",
        "answer": "Он никогда не был под дождем.",
    }
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        riddle = await generate_riddle()
        assert isinstance(riddle, RiddleRound)
        assert riddle.title == fake_json["title"]
        assert riddle.question == fake_json["question"]
        assert riddle.answer == fake_json["answer"]
        mock_ai.assert_awaited_once()


async def test_generate_riddle_retry() -> None:
    """Ретрай при сбое структуры первой попытки."""
    bad_json = {"invalid": "data"}
    good_json = {
        "title": "Дело о часах",
        "question": "Часы остановились в полдень.",
        "answer": "Села батарейка.",
    }
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        side_effect=[bad_json, good_json],
    ) as mock_ai:
        riddle = await generate_riddle()
        assert riddle.title == good_json["title"]
        assert mock_ai.await_count == 2


async def test_check_riddle_attempt_correct() -> None:
    """Оценка верной догадки игрока."""
    fake_json = {
        "is_correct": True,
        "reply": "Блестяще! Вы разгадали тайну.",
    }
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ):
        verdict = await check_riddle_attempt(
            riddle={"question": "q", "answer": "a"},
            user_guess="правильная догадка",
            attempt_num=1,
        )
        assert isinstance(verdict, RiddleVerdict)
        assert verdict.is_correct is True
        assert "Блестяще" in verdict.reply


async def test_check_riddle_attempt_wrong() -> None:
    """Оценка неверной догадки игрока (без подсказок)."""
    fake_json = {
        "is_correct": False,
        "reply": "❌ Неверно. Логика не сходится, думай дальше.",
    }
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ):
        verdict = await check_riddle_attempt(
            riddle={"question": "q", "answer": "a"},
            user_guess="ложная догадка",
            attempt_num=2,
        )
        assert verdict.is_correct is False
        assert "Неверно" in verdict.reply


# ---------------------------------------------------------------------------
# 3. Тесты хендлеров
# ---------------------------------------------------------------------------


async def test_start_riddle_handler() -> None:
    """Старт раунда: генерация загадки, сохранение FSM и отправка сообщения."""
    fake_round = RiddleRound(
        title="Тайна сейфа",
        question="Сейф был открыт ключом изнутри.",
        answer="Ключ уронили в вентиляцию.",
    )
    callback = make_callback()
    state = make_state()

    with patch(
        "games.riddle.handler.generate_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_riddle(callback, state)

    data = await state.get_data()
    assert data["riddle_round"]["title"] == fake_round.title
    assert data["attempts"] == 0
    assert await state.get_state() == RiddleStates.solving.state
    assert len(callback.message.answers) >= 1
    assert fake_round.title in callback.message.answers[-1]


async def test_give_up_riddle_handler() -> None:
    """Сдача: сброс состояния FSM и раскрытие канонического ответа."""
    round_dict = {
        "title": "Тайна сейфа",
        "question": "Загадка про сейф",
        "answer": "Вентиляция была причиной.",
    }
    callback = make_callback()
    state = make_state(
        initial_data={"riddle_round": round_dict},
        initial_state=RiddleStates.solving.state,
    )

    await give_up_riddle(callback, state)

    assert await state.get_state() is None
    assert len(callback.message.edits) == 1
    assert "Вентиляция была причиной." in callback.message.edits[0]
    assert "архив" in callback.message.edits[0]


async def test_process_riddle_guess_correct() -> None:
    """Верный ответ: сброс FSM, похвала ведущего и сохранённая разгадка."""
    round_dict = {
        "title": "Тайна сейфа",
        "question": "Загадка",
        "answer": "Ключ уронили в вентиляцию.",
    }
    state = make_state(
        initial_data={"riddle_round": round_dict, "attempts": 2},
        initial_state=RiddleStates.solving.state,
    )
    message = make_message("Ключ в вентиляции")

    fake_verdict = RiddleVerdict(
        is_correct=True,
        reply="Блестяще! Дело закрыто.",
    )

    with patch(
        "games.riddle.handler.check_riddle_attempt",
        new_callable=AsyncMock,
        return_value=fake_verdict,
    ):
        await process_riddle_guess(message, state)

    assert await state.get_state() is None
    assert len(message.answers) == 1
    assert "Дело раскрыто!" in message.answers[0]
    assert "Попыток: 3" in message.answers[0]
    # Похвала ведущего и каноническая разгадка из FSM идут в одном сообщении.
    assert "Блестяще! Дело закрыто." in message.answers[0]
    assert "Каноническая разгадка:" in message.answers[0]
    assert round_dict["answer"] in message.answers[0]


async def test_process_riddle_guess_wrong() -> None:
    """Неверный ответ: попытка увеличивается, состояние FSM активно."""
    round_dict = {
        "title": "Тайна сейфа",
        "question": "Загадка",
        "answer": "Ответ",
    }
    state = make_state(
        initial_data={"riddle_round": round_dict, "attempts": 0},
        initial_state=RiddleStates.solving.state,
    )
    message = make_message("Неверная версия")

    fake_verdict = RiddleVerdict(
        is_correct=False,
        reply="❌ Неверно. Логика не сходится.",
    )

    with patch(
        "games.riddle.handler.check_riddle_attempt",
        new_callable=AsyncMock,
        return_value=fake_verdict,
    ):
        await process_riddle_guess(message, state)

    assert await state.get_state() == RiddleStates.solving.state
    data = await state.get_data()
    assert data["attempts"] == 1
    assert len(message.answers) == 1
    assert "Неверно" in message.answers[0]
    assert "Попытка #1" in message.answers[0]


async def test_rule_riddle_handler() -> None:
    """Показ правил редактирует сообщение."""
    callback = make_callback()
    await rule_riddle(callback)
    assert len(callback.message.edits) == 1
    assert "Правила игры" in callback.message.edits[0]


class TrackingStatusMessage(FakeMessage):
    """Статусная плашка: запоминает, удалили ли её."""

    def __init__(self, deleted: list[str]) -> None:
        super().__init__()
        self._deleted = deleted

    async def delete(self) -> None:
        self._deleted.append("deleted")


class StatusParentMessage(FakeMessage):
    """Сообщение с кнопкой: ``answer`` отдаёт отслеживаемую плашку."""

    def __init__(self) -> None:
        super().__init__()
        self.deleted: list[str] = []

    async def answer(self, text: str, **kwargs: Any) -> FakeMessage:
        self.answers.append(text)
        return TrackingStatusMessage(self.deleted)


async def test_start_riddle_removes_status_when_ai_fails() -> None:
    """Если нейросеть упала, плашка «🕵️...» всё равно удаляется (finally)."""
    callback = AsyncMock()
    parent = StatusParentMessage()
    callback.message = parent
    state = make_state()

    with (
        patch(
            "games.riddle.handler.generate_riddle",
            new_callable=AsyncMock,
            side_effect=RuntimeError("all models busy"),
        ),
        pytest.raises(RuntimeError),
    ):
        await start_riddle(callback, state)

    assert parent.answers == ["⏳ Детектив изучает материалы дела..."]
    assert parent.deleted == ["deleted"]
    assert await state.get_state() is None


# ---------------------------------------------------------------------------
# 4. Защита от повторов и подпись модели
# ---------------------------------------------------------------------------


async def test_start_riddle_passes_history_and_updates_it() -> None:
    """История уходит в генератор, пополняется и не затирается при новом раунде."""
    state = make_state(initial_data={"riddle_history": ["Старая загадка"]})
    callback = make_callback()
    fake_round = RiddleRound(
        title="Новое дело",
        question="Новая загадка",
        answer="Ответ",
        model_name="primary/gemini-3.5-flash-lite",
    )

    with patch(
        "games.riddle.handler.generate_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ) as mock_gen:
        await start_riddle(callback, state)

    assert mock_gen.await_args.kwargs["exclude_items"] == ["Старая загадка"]
    data = await state.get_data()
    assert data["riddle_history"] == ["Старая загадка", "Новая загадка"]
    # Подпись сработавшей модели выводится в конце сообщения с загадкой.
    assert (
        "🤖 <code>primary/gemini-3.5-flash-lite</code>"
        in (callback.message.answers[-1])
    )


async def test_riddle_history_keeps_last_fifteen_riddles() -> None:
    """История обрезается до 15 последних загадок."""
    previous = [f"загадка{i}" for i in range(15)]
    state = make_state(initial_data={"riddle_history": previous})
    callback = make_callback()
    fake_round = RiddleRound(title="Т", question="новая", answer="О")

    with patch(
        "games.riddle.handler.generate_riddle",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await start_riddle(callback, state)

    data = await state.get_data()
    assert len(data["riddle_history"]) == 15
    assert data["riddle_history"] == previous[1:] + ["новая"]


async def test_generate_riddle_forbids_repeats_and_is_creative() -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    fake_json = {"title": "Т", "question": "В", "answer": "О"}
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await generate_riddle(exclude_items=["Тайна сейфа", "Алиби под дождём"])

    user_prompt = mock_ai.await_args.args[1]
    assert "Тайна сейфа; Алиби под дождём" in user_prompt
    assert "СТРОГИЙ ЗАПРЕТ" in user_prompt
    assert any(word in user_prompt for word in SEED_WORDS)
    assert mock_ai.await_args.kwargs["temperature"] == 1.0


async def test_check_riddle_attempt_uses_low_temperature() -> None:
    """Проверка версии идёт при temperature=0.2 (стабильнее)."""
    fake_json = {"is_correct": False, "reply": "мимо"}
    with patch(
        "games.riddle.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await check_riddle_attempt(
            riddle={"question": "q", "answer": "a"},
            user_guess="попытка",
            attempt_num=1,
        )

    assert mock_ai.await_args.kwargs["temperature"] == 0.2
