"""Тесты для игры «✅❌ Правда или ложь»: клавиатуры, модель ИИ и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types

from common_keyboards import MainCb
from games.truth.ai import (
    TOPIC_FOCUS,
    TruthRound,
    _parse_bool,
    _topic_hint,
    generate_truth_round,
)
from games.truth.handler import (
    change_topic_menu,
    check_truth_answer,
    next_truth_round,
    select_topic_and_start_round,
)
from games.truth.keyboards import (
    TRUTH_TOPICS,
    TruthAnswerCallback,
    TruthCb,
    TruthTopicCallback,
    truth_after_answer_keyboard,
    truth_game_keyboard,
    truth_topics_keyboard,
)
from services.ai_client import SEED_WORDS

# ---------------------------------------------------------------------------
# Тестовые хелперы и моки
# ---------------------------------------------------------------------------


class FakeMessage:
    """Фейковый объект Message для тестирования хендлеров aiogram без сети."""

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
    """Подменяет aiogram.types.Message на FakeMessage для isinstance-проверок."""
    monkeypatch.setattr(types, "Message", FakeMessage)


def make_callback() -> AsyncMock:
    """Создаёт мок CallbackQuery с фейковым сообщением."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    return callback


def make_state(initial_data: dict[str, Any] | None = None) -> AsyncMock:
    """Создаёт мок FSMContext с реальным сохранением данных в словарь."""
    state = AsyncMock()
    stored = dict(initial_data or {})

    async def get_data() -> dict[str, Any]:
        return stored

    async def update_data(**kwargs: Any) -> None:
        stored.update(kwargs)

    state.get_data.side_effect = get_data
    state.update_data.side_effect = update_data
    return state


def get_callback_data(markup: types.InlineKeyboardMarkup) -> list[str]:
    """Извлекает список всех callback_data из разметки клавиатуры."""
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур
# ---------------------------------------------------------------------------


def test_truth_topics_keyboard_structure() -> None:
    """Клавиатура тем: 18 тем и выход (раскладка 9 пар + кнопка меню)."""
    markup = truth_topics_keyboard()
    callbacks = get_callback_data(markup)

    # 18 тем + 1 кнопка назад = 19 кнопок
    assert len(callbacks) == 19
    assert MainCb.MENU_LOGIC_LAB in callbacks

    # Проверяем, что колбэки всех 18 тем упакованы через TruthTopicCallback
    for topic_id in TRUTH_TOPICS:
        packed = TruthTopicCallback(topic=topic_id).pack()
        assert packed in callbacks

    # Проверяем структуру строк (2, 2, 2, 2, 2, 2, 2, 2, 2, 1)
    assert len(markup.inline_keyboard) == 10
    assert [len(row) for row in markup.inline_keyboard] == [
        2,
        2,
        2,
        2,
        2,
        2,
        2,
        2,
        2,
        1,
    ]


def test_truth_game_keyboard_structure() -> None:
    """Клавиатура раунда: Правда, Ложь, Сменить тему, Меню логический игр (2, 2)."""
    markup = truth_game_keyboard()
    callbacks = get_callback_data(markup)

    true_cb = TruthAnswerCallback(choice=True).pack()
    false_cb = TruthAnswerCallback(choice=False).pack()

    assert true_cb in callbacks
    assert false_cb in callbacks
    assert TruthCb.CHOOSE_TOPIC in callbacks
    assert MainCb.MENU_LOGIC_LAB in callbacks

    # Раскладка (2, 2): 2 строки по 2 кнопки
    assert len(markup.inline_keyboard) == 2
    assert len(markup.inline_keyboard[0]) == 2
    assert len(markup.inline_keyboard[1]) == 2
    assert markup.inline_keyboard[0][0].callback_data == true_cb
    assert markup.inline_keyboard[0][1].callback_data == false_cb
    assert markup.inline_keyboard[1][0].callback_data == TruthCb.CHOOSE_TOPIC
    assert markup.inline_keyboard[1][1].callback_data == MainCb.MENU_LOGIC_LAB


def test_truth_after_answer_keyboard_structure() -> None:
    """Клавиатура после ответа:
    кнопки Дальше, Сменить тему и Вернуться в меню логический игр."""
    markup = truth_after_answer_keyboard()
    callbacks = get_callback_data(markup)

    assert callbacks == [
        TruthCb.NEXT,
        TruthCb.CHOOSE_TOPIC,
        MainCb.MENU_LOGIC_LAB,
    ]
    # Раскладка (1, 2)
    assert len(markup.inline_keyboard) == 2
    assert len(markup.inline_keyboard[0]) == 1
    assert len(markup.inline_keyboard[1]) == 2


# ---------------------------------------------------------------------------
# 2. Тесты модели и генерации AI (TruthRound, parse_bool, generate_truth_round)
# ---------------------------------------------------------------------------


def test_parse_bool() -> None:
    """Проверка корректной обработки булевых значений и строковых представлений."""
    assert _parse_bool(True) is True
    assert _parse_bool(False) is False
    assert _parse_bool("True") is True
    assert _parse_bool("true") is True
    assert _parse_bool("да") is True
    assert _parse_bool("1") is True
    assert _parse_bool("False") is False
    assert _parse_bool("false") is False
    assert _parse_bool("0") is False
    assert _parse_bool("нет") is False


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


async def test_generate_truth_round_success() -> None:
    """Успешная генерация раунда из корректного JSON-ответа."""
    fake_json = {
        "statement": "Бананы радиоактивны из-за калия-40.",
        "is_true": True,
        "explanation": "В бананах действительно содержится изотоп калий-40.",
    }
    with patch(
        "games.truth.ai.ask_ai_json", new_callable=AsyncMock, return_value=fake_json
    ) as mock_ai:
        round_data = await generate_truth_round("🌍 Наука и мир")
        assert isinstance(round_data, TruthRound)
        assert round_data.topic == "🌍 Наука и мир"
        assert round_data.statement == fake_json["statement"]
        assert round_data.is_true is True
        assert round_data.explanation == fake_json["explanation"]
        mock_ai.assert_awaited_once()


async def test_generate_truth_round_retry_on_bad_structure() -> None:
    """Повторный запрос при неполной структуре JSON в первой попытке."""
    bad_json = {"statement": "Только одно поле"}
    good_json = {
        "statement": "Эйфелева башня летом растет на 15 см.",
        "is_true": True,
        "explanation": "Тепловое расширение металла увеличивает высоту башни.",
    }
    with patch(
        "games.truth.ai.ask_ai_json",
        new_callable=AsyncMock,
        side_effect=[bad_json, good_json],
    ) as mock_ai:
        round_data = await generate_truth_round("🌍 Наука и мир")
        assert round_data.statement == good_json["statement"]
        assert mock_ai.await_count == 2


async def test_generate_truth_round_failure_after_retries() -> None:
    """Вызов RuntimeError, если обе попытки завершились битой структурой."""
    bad_json = {"invalid": "data"}
    with (
        patch(
            "games.truth.ai.ask_ai_json",
            new_callable=AsyncMock,
            return_value=bad_json,
        ),
        pytest.raises(KeyError),
    ):
        await generate_truth_round("Кино")


# ---------------------------------------------------------------------------
# 3. Тесты логики хендлеров и FSM
# ---------------------------------------------------------------------------


async def test_check_truth_answer_correct() -> None:
    """При правильном ответе сообщение отправляется с похвалой и пояснением."""
    round_data = {
        "topic": "🎬 Кино",
        "statement": "Фильм снимался задом наперёд.",
        "is_true": True,
        "explanation": "Режиссёр действительно снял финал первым.",
    }
    callback = make_callback()
    state = make_state({"truth_round": round_data})
    callback_data = TruthAnswerCallback(choice=True)

    await check_truth_answer(callback, callback_data, state)

    data = await state.get_data()
    # Счётчик серии побед не должен сохраняться
    assert "truth_streak" not in data
    assert len(callback.message.answers) == 1
    answer_text = callback.message.answers[0]
    assert "Верно!" in answer_text
    assert "Пояснение:" in answer_text
    assert "Серия побед" not in answer_text


async def test_check_truth_answer_wrong() -> None:
    """При неверном ответе сообщение отправляется с уведомлением об ошибке."""
    round_data = {
        "topic": "💻 IT и технологии",
        "statement": "Первый компьютерный баг был настоящим мотыльком.",
        "is_true": True,
        "explanation": "Грейс Хоппер извлекла мотылька из реле Mark II.",
    }
    callback = make_callback()
    state = make_state({"truth_round": round_data})
    callback_data = TruthAnswerCallback(choice=False)

    await check_truth_answer(callback, callback_data, state)

    data = await state.get_data()
    assert "truth_streak" not in data
    assert len(callback.message.answers) == 1
    answer_text = callback.message.answers[0]
    assert "Не угадал" in answer_text
    assert "Пояснение:" in answer_text
    assert "Серия побед" not in answer_text


async def test_check_truth_answer_expired_round() -> None:
    """При отсутствии данных раунда в FSM выводится сообщение об устаревшем раунде."""
    callback = make_callback()
    state = make_state({})
    callback_data = TruthAnswerCallback(choice=True)

    await check_truth_answer(callback, callback_data, state)

    assert len(callback.message.answers) == 1
    assert "Раунд устарел" in callback.message.answers[0]


async def test_select_topic_and_start_round() -> None:
    """Выбор темы генерирует раунд и отправляет карточку с вопросом."""
    fake_round = TruthRound(
        topic="📖 Русская литература",
        statement=(
            "Шерлок Холмс никогда не говорил «Элементарно, Ватсон» в романах Дойла."
        ),
        is_true=True,
        explanation="Фраза появилась в театральных постановках.",
    )
    callback = make_callback()
    state = make_state({})
    callback_data = TruthTopicCallback(topic="ru_lit")

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await select_topic_and_start_round(callback, callback_data, state)

    data = await state.get_data()
    assert data["truth_topic"] == "📖 Русская литература"
    assert data["truth_round"]["statement"] == fake_round.statement
    assert "truth_streak" not in data

    # Проверяем, что вопрос отправлен пользователю
    assert len(callback.message.answers) >= 1
    last_answer = callback.message.answers[-1]
    assert "Правда или ложь?" in last_answer
    assert fake_round.statement in last_answer


async def test_next_truth_round_with_topic() -> None:
    """Кнопка «Дальше» генерирует следующий вопрос по сохраненной теме."""
    fake_round = TruthRound(
        topic="🎬 Кино",
        statement="В фильме «Властелин Колец» сломали палец.",
        is_true=True,
        explanation="Вигго Мортенсен сломал палец ноги, ударив по шлему.",
    )
    callback = make_callback()
    state = make_state({"truth_topic": "🎬 Кино"})

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await next_truth_round(callback, state)

    data = await state.get_data()
    assert data["truth_round"]["statement"] == fake_round.statement
    assert "truth_streak" not in data
    last_answer = callback.message.answers[-1]
    assert fake_round.statement in last_answer


async def test_next_truth_round_without_topic() -> None:
    """Если тема не сохранена в FSM, кнопка «Дальше» предлагает выбрать тему."""
    callback = make_callback()
    state = make_state({})

    await next_truth_round(callback, state)

    assert len(callback.message.edits) == 1
    assert "Тема не найдена" in callback.message.edits[0]


async def test_change_topic_menu() -> None:
    """Кнопка «Сменить тему» возвращает меню выбора тем."""
    callback = make_callback()
    await change_topic_menu(callback)
    assert len(callback.message.answers) == 1
    assert "Выбери тему викторины:" in callback.message.answers[0]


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


@pytest.mark.parametrize(
    ("handler", "assigned"),
    [
        (select_topic_and_start_round, True),
        (next_truth_round, False),
    ],
)
async def test_truth_removes_status_when_ai_fails(handler: Any, assigned: bool) -> None:
    """При сбое нейросети плашка «⏳ Генерирую факт...» всё равно удаляется."""
    callback = AsyncMock()
    parent = StatusParentMessage()
    callback.message = parent
    state = make_state({"truth_topic": "🎬 Кино"} if not assigned else {})
    callback_data = TruthTopicCallback(topic="cinema")
    args: tuple[Any, ...] = (
        (callback, callback_data, state) if assigned else (callback, state)
    )

    with (
        patch(
            "games.truth.handler.generate_truth_round",
            new_callable=AsyncMock,
            side_effect=RuntimeError("all models busy"),
        ),
        pytest.raises(RuntimeError),
    ):
        await handler(*args)

    assert parent.answers == ["⏳ Генерирую факт..."]
    assert parent.deleted == ["deleted"]


# ---------------------------------------------------------------------------
# 4. Защита от повторов и подпись модели
# ---------------------------------------------------------------------------


async def test_select_topic_passes_history_and_updates_it() -> None:
    """История уходит в генератор, пополняется и не затирается при новом раунде."""
    state = make_state(initial_data={"truth_history": ["Старое утверждение"]})
    callback = make_callback()
    callback_data = TruthTopicCallback(topic="cinema")
    fake_round = TruthRound(
        topic="🎬 Кино",
        statement="Новое утверждение",
        is_true=True,
        explanation="Пояснение",
        model_name="primary/gemini-3.5-flash-lite",
    )

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ) as mock_gen:
        await select_topic_and_start_round(callback, callback_data, state)

    assert mock_gen.await_args.kwargs["exclude_items"] == ["Старое утверждение"]
    data = await state.get_data()
    assert data["truth_history"] == ["Старое утверждение", "Новое утверждение"]
    assert (
        "🤖 <code>primary/gemini-3.5-flash-lite</code>"
        in (callback.message.answers[-1])
    )


async def test_truth_history_keeps_last_fifteen_statements() -> None:
    """История обрезается до 15 последних утверждений."""
    previous = [f"утверждение{i}" for i in range(15)]
    state = make_state(initial_data={"truth_history": previous})
    callback = make_callback()
    callback_data = TruthTopicCallback(topic="cinema")
    fake_round = TruthRound(
        topic="🎬 Кино", statement="новое", is_true=False, explanation=""
    )

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await select_topic_and_start_round(callback, callback_data, state)

    data = await state.get_data()
    assert len(data["truth_history"]) == 15
    assert data["truth_history"] == previous[1:] + ["новое"]


async def test_next_truth_round_passes_history() -> None:
    """Кнопка «следующий факт» тоже передаёт историю в генератор."""
    state = make_state(
        initial_data={
            "truth_topic": "🎬 Кино",
            "truth_history": ["Было"],
        }
    )
    callback = make_callback()
    fake_round = TruthRound(
        topic="🎬 Кино", statement="Будет", is_true=True, explanation=""
    )

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ) as mock_gen:
        await next_truth_round(callback, state)

    assert mock_gen.await_args.kwargs["exclude_items"] == ["Было"]
    data = await state.get_data()
    assert data["truth_history"] == ["Было", "Будет"]


async def test_generate_truth_round_forbids_repeats_and_is_creative() -> None:
    """Запрет повторов, творческое слово и temperature=1.0 попадают в запрос."""
    fake_json = {"statement": "s", "is_true": True, "explanation": "e"}
    with patch(
        "games.truth.ai.ask_ai_json",
        new_callable=AsyncMock,
        return_value=fake_json,
    ) as mock_ai:
        await generate_truth_round("🎬 Кино", exclude_items=["Бананы радиоактивны"])

    user_prompt = mock_ai.await_args.args[1]
    assert "Бананы радиоактивны" in user_prompt
    assert "СТРОГИЙ ЗАПРЕТ" in user_prompt
    assert any(word in user_prompt for word in SEED_WORDS)
    assert mock_ai.await_args.kwargs["temperature"] == 1.0
