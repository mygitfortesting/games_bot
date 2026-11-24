"""Тесты игры «🧠 Мозгобойня»: клавиатуры, AI-модели и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types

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
    MozgCb,
    mozg_finished_kb,
    mozg_menu_kb,
    mozg_rule_kb,
    mozg_solving_kb,
)
from services.ai_client import SEED_WORDS

# ---------------------------------------------------------------------------
# Фейковые объекты Telegram и FSM
# ---------------------------------------------------------------------------


class FakeMessage:
    """Фейковый Message: копит ответы, правки и удалённые сообщения."""

    def __init__(self) -> None:
        self.answers: list[str] = []
        self.edits: list[str] = []
        self.deleted: list[FakeMessage] = []

    async def answer(self, text: str, **kwargs: Any) -> "FakeMessage":
        self.answers.append(text)
        # Новое «сообщение» ради удаления статуса храним отдельным объектом.
        child = FakeMessage()
        child.answers = self.answers
        return child

    async def edit_text(self, text: str, **kwargs: Any) -> "FakeMessage":
        self.edits.append(text)
        return self

    async def delete(self) -> None:
        pass


class StatusMessage(FakeMessage):
    """Статусное сообщение «⏳ Готовлю вопрос...»: фиксирует удаление."""

    def __init__(self, deleted: list[str]) -> None:
        super().__init__()
        self._deleted = deleted

    async def delete(self) -> None:
        self._deleted.append("deleted")


class ParentMessage(FakeMessage):
    """Сообщение с кнопкой: ``answer`` отдаёт статусное сообщение."""

    def __init__(self) -> None:
        super().__init__()
        self.status_messages: list[str] = []

    async def answer(self, text: str, **kwargs: Any) -> FakeMessage:
        self.answers.append(text)
        self.status_messages.append(text)
        return StatusMessage(self.deleted)


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет types.Message на FakeMessage, чтобы не трогать Telegram."""
    monkeypatch.setattr(types, "Message", ParentMessage)


def make_callback() -> AsyncMock:
    """Мок CallbackQuery с настоящим сообщением-предком."""
    callback = AsyncMock()
    callback.message = ParentMessage()
    return callback


def make_message(text: str = "") -> AsyncMock:
    """Мок входящего текстового сообщения с накоплением ответов."""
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
    """Мок FSMContext с сохранением данных и состояния."""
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
    """Извлекает все callback_data из клавиатуры по порядку."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур
# ---------------------------------------------------------------------------


def test_mozg_menu_kb() -> None:
    """Стартовое меню: старт и правила в одном ряду, главное меню ниже."""
    markup = mozg_menu_kb()
    assert get_callback_data(markup) == [
        MozgCb.START,
        MozgCb.RULES,
        MainCb.MENU_MAIN,
    ]
    assert [len(row) for row in markup.inline_keyboard] == [2, 1]


def test_mozg_rule_kb() -> None:
    """Клавиатура правил: запуск раунда и возврат в главное меню."""
    markup = mozg_rule_kb()
    assert get_callback_data(markup) == [MozgCb.START, MainCb.MENU_MAIN]
    assert [len(row) for row in markup.inline_keyboard] == [1, 1]


def test_mozg_solving_kb() -> None:
    """Клавиатура раунда: «Я сдаюсь» и кнопка главного меню."""
    markup = mozg_solving_kb()
    assert get_callback_data(markup) == [MozgCb.GIVE_UP, MainCb.MENU_MAIN]


def test_mozg_finished_kb() -> None:
    """Клавиатура после победы/сдачи: следующий вопрос и главное меню."""
    markup = mozg_finished_kb()
    assert get_callback_data(markup) == [MozgCb.START, MainCb.MENU_MAIN]


def test_mozg_signals() -> None:
    """Сигналы игры имеют префикс ``mozg:``."""
    assert MozgCb.START == "mozg:start"
    assert MozgCb.RULES == "mozg:rules"
    assert MozgCb.GIVE_UP == "mozg:give_up"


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
    assert len(callback.message.answers) == 1
    assert "Мозгобойня" in callback.message.answers[0]
    assert callback.message.edits == []
    assert await state.get_state() is None


async def test_rule_mozg_handler() -> None:
    """Экран правил описывает форматы, отсутствие подсказок и сдачу."""
    callback = make_callback()

    await rule_mozg(callback)

    assert len(callback.message.answers) == 1
    rules = callback.message.answers[0]
    assert "Правила игры «Мозгобойня»" in rules
    for fragment in ("Чёрный ящик", "Что объединяет?", "Логика и эрудиция"):
        assert fragment in rules
    assert "НЕ даёт подсказок" in rules
    assert "🏳️ Я сдаюсь" in rules


# ---------------------------------------------------------------------------
# 2. Тесты AI-моделей
# ---------------------------------------------------------------------------


async def test_generate_mozg_round_success() -> None:
    """Успешный парсинг JSON вопроса «Мозгобойни»."""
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


async def test_check_mozg_attempt_correct() -> None:
    """Верный ответ игрока: is_correct=True и разбор ведущего."""
    fake_json = {
        "is_correct": True,
        "reply": "Точно в цель! Разбор: ...",
    }
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ):
        verdict = await check_mozg_attempt(
            round_data={"category": "c", "question": "q", "answer": "Время"},
            user_guess="время",
            attempt_num=1,
        )

    assert isinstance(verdict, MozgVerdict)
    assert verdict.is_correct is True
    assert verdict.reply == fake_json["reply"]


async def test_check_mozg_attempt_wrong() -> None:
    """Неверный ответ: is_correct=False и нейтральная фраза."""
    fake_json = {"is_correct": "false", "reply": "❌ Неверно, думай дальше"}
    with patch(
        "games.mozgoboynya.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ):
        verdict = await check_mozg_attempt(
            round_data={"answer": "Время"},
            user_guess="деньги",
            attempt_num=2,
        )

    assert verdict.is_correct is False
    assert verdict.reply == "❌ Неверно, думай дальше"


# ---------------------------------------------------------------------------
# 3. Тесты хендлеров
# ---------------------------------------------------------------------------


async def test_start_mozg_handler() -> None:
    """Старт раунда: статус удаляется, вопрос приходит новым сообщением."""
    fake_round = MozgRound(
        category="🔗 Что объединяет?",
        question="Что общего у бутылки, бензина и политика?",
        answer="Пробка. И всем свойственно лопатьcя.",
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
    assert callback.message.status_messages[0] == "⏳ Готовлю вопрос..."
    assert callback.message.deleted == ["deleted"]
    assert fake_round.question in callback.message.answers[-1]
    assert fake_round.category in callback.message.answers[-1]


async def test_give_up_mozg_handler() -> None:
    """Сдача: ответ раскрывается новым сообщением, FSM сбрасывается."""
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
    assert callback.message.edits == []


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
    assert len(message.answers) == 1
    assert "Точное попадание" in message.answers[0]
    # Похвала ведущего и канонический ответ из FSM идут в одном сообщении.
    assert "Ведущий аплодирует!" in message.answers[0]
    assert round_dict["answer"] in message.answers[0]
    assert message.answers[0].index("Ведущий аплодирует!") < message.answers[0].index(
        round_dict["answer"]
    )


async def test_process_mozg_guess_wrong() -> None:
    """Неверный ответ: нейтральный отказ без ответа и рост числа попыток."""
    round_dict = {"category": "c", "question": "q", "answer": "Секретная разгадка"}
    state = make_state(
        initial_data={"mozg_round": round_dict, "attempts": 0},
        initial_state=MozgStates.solving.state,
    )
    message = make_message("деньги")
    verdict = MozgVerdict(is_correct=False, reply="Пока мимо — попробуй другую версию")

    with patch(
        "games.mozgoboynya.handler.check_mozg_attempt",
        new_callable=AsyncMock,
        return_value=verdict,
    ):
        await process_mozg_guess(message, state)

    assert await state.get_state() == MozgStates.solving.state
    data = await state.get_data()
    assert data["attempts"] == 1
    assert len(message.answers) == 1
    assert "Пока мимо" in message.answers[0]
    # Главное правило игры: ни одной детали ответа в отказе.
    assert "Секретная разгадка" not in message.answers[0]


async def test_process_mozg_guess_wrong_empty_reply() -> None:
    """Пустой ответ модели заменяется нейтральным отказом из запасного списка."""
    round_dict = {"category": "c", "question": "q", "answer": "разгадка"}
    state = make_state(
        initial_data={"mozg_round": round_dict, "attempts": 0},
        initial_state=MozgStates.solving.state,
    )
    message = make_message("что-то")
    verdict = MozgVerdict(is_correct=False, reply="   ")

    with patch(
        "games.mozgoboynya.handler.check_mozg_attempt",
        new_callable=AsyncMock,
        return_value=verdict,
    ):
        await process_mozg_guess(message, state)

    assert "❌ Неверно, думай дальше" in message.answers[0]
    assert "разгадка" not in message.answers[0]


class FailingStatusMessage(FakeMessage):
    """Статусная плашка, которая запоминает удаление."""

    def __init__(self, deleted: list[str]) -> None:
        super().__init__()
        self._deleted = deleted

    async def delete(self) -> None:
        self._deleted.append("deleted")


class FailingParentMessage(ParentMessage):
    """Сообщение с кнопкой: ``answer`` отдаёт отслеживаемую плашку."""

    def __init__(self) -> None:
        super().__init__()
        self.status_messages = []
        self.deleted: list[str] = []

    async def answer(self, text: str, **kwargs: Any) -> FakeMessage:
        self.answers.append(text)
        self.status_messages.append(text)
        return FailingStatusMessage(self.deleted)


@pytest.fixture
def failing_parent(monkeypatch: pytest.MonkeyPatch) -> FailingParentMessage:
    """Подменяет types.Message так, чтобы статусная плашка была отслеживаемой."""
    monkeypatch.setattr(types, "Message", FailingParentMessage)
    return FailingParentMessage()


async def test_start_mozg_removes_status_when_ai_fails(
    failing_parent: FailingParentMessage,
) -> None:
    """Если нейросеть упала, плашка «⏳ Готовлю вопрос...» всё равно удаляется."""
    callback = AsyncMock()
    callback.message = failing_parent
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

    assert failing_parent.status_messages == ["⏳ Готовлю вопрос..."]
    assert failing_parent.deleted == ["deleted"]
    assert await state.get_state() is None


# ---------------------------------------------------------------------------
# 4. Защита от повторов и подпись модели
# ---------------------------------------------------------------------------


async def test_start_mozg_passes_history_and_updates_it() -> None:
    """История уходит в генератор, пополняется и не затирается при новом раунде."""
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
    assert len(data["mozg_history"]) == 15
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
