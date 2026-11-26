"""Тесты для игры «✅❌ Правда или ложь»: клавиатуры, модель ИИ и хендлеры."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import types
from conftest import FakeMessage as BaseFakeMessage
from conftest import callbacks_of

from common_keyboards import MainCb
from games.truth.ai import (
    TOPIC_FOCUS,
    TruthRound,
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
    TruthButton,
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


# ---------------------------------------------------------------------------
# 1. Тесты клавиатур
# ---------------------------------------------------------------------------


def test_truth_topics_keyboard_structure() -> None:
    """Клавиатура тем: сигналы всех 18 тем и кнопка выхода в логические игры."""
    callbacks = callbacks_of(truth_topics_keyboard())
    expected = {TruthTopicCallback(topic=topic_id).pack() for topic_id in TRUTH_TOPICS}

    assert expected <= callbacks
    assert MainCb.MENU_LOGIC_LAB in callbacks


def test_truth_game_keyboard_structure() -> None:
    """Клавиатура раунда: Правда, Ложь, Сменить тему, меню логических игр."""
    assert callbacks_of(truth_game_keyboard()) == {
        TruthAnswerCallback(choice=True).pack(),
        TruthAnswerCallback(choice=False).pack(),
        TruthCb.CHOOSE_TOPIC,
        MainCb.MENU_LOGIC_LAB,
    }


def test_truth_after_answer_keyboard_structure() -> None:
    """Клавиатура после ответа: Дальше, Сменить тему, меню логических игр."""
    assert callbacks_of(truth_after_answer_keyboard()) == {
        TruthCb.NEXT,
        TruthCb.CHOOSE_TOPIC,
        MainCb.MENU_LOGIC_LAB,
    }


def test_truth_buttons_keep_single_signal_for_choices() -> None:
    """Кнопки ответа упаковывают выбор сами и делят сигнал с фабрикой."""
    assert TruthButton.TRUE.cb == TruthAnswerCallback(choice=True).pack()
    assert TruthButton.FALSE.cb == TruthAnswerCallback(choice=False).pack()


# ---------------------------------------------------------------------------
# 2. Тесты модели и генерации AI (TruthRound, generate_truth_round)
# ---------------------------------------------------------------------------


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
    """KeyError, если обе попытки завершились битой структурой."""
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


# ---------------------------------------------------------------------------
# 3. Тесты логики хендлеров и FSM
# ---------------------------------------------------------------------------


ROUND_TRUE: dict[str, Any] = {
    "topic": "🎬 Кино",
    "statement": "Фильм снимался задом наперёд.",
    "is_true": True,
    "explanation": "Режиссёр действительно снял финал первым.",
}


@pytest.mark.parametrize(("choice", "expected"), [(True, "✅"), (False, "❌")])
async def test_check_truth_answer_parses_choice(choice: bool, expected: str) -> None:
    """Ответ сравнивается с is_true раунда; серия побед в FSM не пишется."""
    callback = make_callback()
    state = make_state({"truth_round": ROUND_TRUE})

    await check_truth_answer(callback, TruthAnswerCallback(choice=choice), state)

    data = await state.get_data()
    assert "truth_streak" not in data
    answer_text = callback.message.answers[-1]
    assert expected in answer_text
    assert ROUND_TRUE["explanation"] in answer_text
    assert "Серия побед" not in answer_text


async def test_check_truth_answer_expired_round() -> None:
    """При отсутствии данных раунда в FSM выводится сообщение об устаревшем раунде."""
    callback = make_callback()
    state = make_state({})

    await check_truth_answer(callback, TruthAnswerCallback(choice=True), state)

    assert "Раунд устарел" in callback.message.answers[-1]


async def test_select_topic_and_start_round() -> None:
    """Выбор темы генерирует раунд, закрепляет тему и отправляет карточку."""
    fake_round = TruthRound(
        topic="📖 Русская литература",
        statement="Шерлок Холмс никогда не говорил «Элементарно, Ватсон».",
        is_true=True,
        explanation="Фраза появилась в театральных постановках.",
    )
    callback = make_callback()
    state = make_state({})

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await select_topic_and_start_round(
            callback, TruthTopicCallback(topic="ru_lit"), state
        )

    data = await state.get_data()
    assert data["truth_topic"] == fake_round.topic
    assert data["truth_round"]["statement"] == fake_round.statement
    assert "truth_streak" not in data
    last_answer = callback.message.answers[-1]
    assert "Правда или ложь?" in last_answer
    assert fake_round.statement in last_answer


async def test_next_truth_round_passes_history() -> None:
    """Кнопка «Дальше» генерирует факт по сохранённой теме с историей."""
    state = make_state(
        initial_data={"truth_topic": "🎬 Кино", "truth_history": ["Было"]}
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
    assert data["truth_round"]["statement"] == "Будет"
    assert data["truth_history"] == ["Было", "Будет"]
    assert fake_round.statement in callback.message.answers[-1]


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
    assert "Выбери тему викторины:" in callback.message.answers[-1]


# ---------------------------------------------------------------------------
# 4. Статусная плашка, защита от повторов и подпись модели
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("from_topic", [True, False])
async def test_truth_removes_status_when_ai_fails(from_topic: bool) -> None:
    """При сбое нейросети плашка «⏳ Генерирую факт...» всё равно удаляется."""
    callback = AsyncMock()
    callback.message = FakeMessage()
    status = FakeMessage()
    status_deleted = False

    async def delete() -> None:
        nonlocal status_deleted
        status_deleted = True

    status.delete = delete  # type: ignore[method-assign]
    callback.message.answer = AsyncMock(return_value=status)
    state = make_state({} if from_topic else {"truth_topic": "🎬 Кино"})

    with (
        patch(
            "games.truth.handler.generate_truth_round",
            new_callable=AsyncMock,
            side_effect=RuntimeError("all models busy"),
        ),
        pytest.raises(RuntimeError),
    ):
        if from_topic:
            await select_topic_and_start_round(
                callback, TruthTopicCallback(topic="cinema"), state
            )
        else:
            await next_truth_round(callback, state)

    assert status_deleted is True


async def test_select_topic_passes_history_and_updates_it() -> None:
    """История уходит в генератор, пополняется и не затирается при новом раунде."""
    state = make_state(initial_data={"truth_history": ["Старое утверждение"]})
    callback = make_callback()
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
        await select_topic_and_start_round(
            callback, TruthTopicCallback(topic="cinema"), state
        )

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
    fake_round = TruthRound(
        topic="🎬 Кино", statement="новое", is_true=False, explanation=""
    )

    with patch(
        "games.truth.handler.generate_truth_round",
        new_callable=AsyncMock,
        return_value=fake_round,
    ):
        await select_topic_and_start_round(
            callback, TruthTopicCallback(topic="cinema"), state
        )

    data = await state.get_data()
    assert data["truth_history"] == previous[1:] + ["новое"]
