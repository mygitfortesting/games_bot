"""Хендлеры игры «✅❌ Правда или ложь»."""

import contextlib
import random
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext

from games.truth.ai import TruthRound, generate_truth_round
from games.truth.keyboards import (
    TRUTH_TOPICS,
    TruthAnswerCallback,
    TruthCb,
    TruthTopicCallback,
    truth_after_answer_keyboard,
    truth_game_keyboard,
    truth_topics_keyboard,
)

truth_router = Router(name="truth")

# Список конкретных тем для выбора при нажатии «🎲 Случайная тема»
SPECIFIC_TOPICS = [t for k, t in TRUTH_TOPICS.items() if k != "random"]

# Сколько последних утверждений держим в истории: их викторина не повторяет.
TRUTH_HISTORY_LIMIT = 15


def _model_footer(model_name: str) -> str:
    """Аккуратная подпись с названием сработавшей модели (пусто, если неизвестно)."""
    return f"\n\n🤖 <code>{model_name}</code>" if model_name else ""


def _round_text(topic_title: str, round_data: TruthRound) -> str:
    """Собирает текст сообщения с утверждением текущего раунда."""
    return (
        f"<b>Тема:</b> {topic_title}\n\n"
        f"❓ <b>Правда или ложь?</b>\n\n"
        f"«{round_data.statement}»"
        f"{_model_footer(round_data.model_name)}"
    )


async def _start_round(
    status_message: types.Message,
    topic_title: str,
    exclude_items: list[str] | None = None,
) -> TruthRound:
    """Генерирует факт и гарантированно убирает плашку «⏳ Генерирую факт...».

    Плашка удаляется в ``finally``, поэтому не остаётся висеть даже тогда,
    когда нейросеть вернула ошибку и хендлер упал.
    """
    try:
        return await generate_truth_round(topic_title, exclude_items=exclude_items)
    finally:
        # Сообщение могло устареть или уже быть удалённым — это не наш сбой.
        with contextlib.suppress(TelegramBadRequest):
            await status_message.delete()


@truth_router.callback_query(TruthTopicCallback.filter())
async def select_topic_and_start_round(
    callback: types.CallbackQuery,
    callback_data: TruthTopicCallback,
    state: FSMContext,
) -> None:
    """Обрабатывает выбор темы и запускает первый раунд викторины."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    if callback_data.topic == "random":
        topic_title = random.choice(SPECIFIC_TOPICS)
    else:
        topic_title = TRUTH_TOPICS.get(callback_data.topic, callback_data.topic)

    status_message = await callback.message.answer("⏳ Генерирую факт...")

    # История живёт в FSM между раундами игры: выбор темы её не затирает.
    history: list[str] = list((await state.get_data()).get("truth_history") or [])
    round_data: TruthRound = await _start_round(
        status_message, topic_title, exclude_items=history
    )
    history = [*history, round_data.statement][-TRUTH_HISTORY_LIMIT:]

    await state.update_data(
        truth_round=asdict(round_data),
        truth_topic=topic_title,
        truth_history=history,
    )

    await callback.message.answer(
        _round_text(topic_title, round_data),
        reply_markup=truth_game_keyboard(),
        parse_mode="HTML",
    )


@truth_router.callback_query(TruthAnswerCallback.filter())
async def check_truth_answer(
    callback: types.CallbackQuery,
    callback_data: TruthAnswerCallback,
    state: FSMContext,
) -> None:
    """Проверяет ответ игрока и обновляет сообщение с результатом прямо на месте."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    round_data: dict | None = data.get("truth_round")
    if not round_data:
        await callback.message.answer(
            "Раунд устарел. Выбери тему, чтобы начать заново:",
            reply_markup=truth_topics_keyboard(),
        )
        return

    is_true: bool = bool(round_data["is_true"])
    is_correct: bool = callback_data.choice == is_true

    if is_correct:
        header = "✅ <b>Верно! Ты раскусил(а) этот факт!</b>"
    else:
        header = "❌ <b>Не угадал(а)! Ловушка сработала.</b>"

    verdict = (
        "✅ <b>Это чистая правда!</b>"
        if is_true
        else "❌ <b>Это правдоподобная выдумка!</b>"
    )

    statement = round_data["statement"]
    explanation = round_data["explanation"]

    result_text = (
        f"{header}\n\n"
        f"Утверждение: «{statement}»\n"
        f"Вердикт: {verdict}\n\n"
        f"💡 <b>Пояснение:</b>\n{explanation}"
    )

    await callback.message.answer(
        result_text,
        reply_markup=truth_after_answer_keyboard(),
        parse_mode="HTML",
    )


@truth_router.callback_query(F.data == TruthCb.NEXT)
async def next_truth_round(
    callback: types.CallbackQuery,
    state: FSMContext,
) -> None:
    """Генерирует следующий факт по ранее выбранной теме."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    topic: str | None = data.get("truth_topic")
    if not topic:
        await callback.message.edit_text(
            "Тема не найдена. Выбери тему викторины:",
            reply_markup=truth_topics_keyboard(),
        )
        return

    status_message = await callback.message.answer("⏳ Генерирую факт...")
    history: list[str] = list(data.get("truth_history") or [])
    round_data: TruthRound = await _start_round(
        status_message, topic, exclude_items=history
    )
    history = [*history, round_data.statement][-TRUTH_HISTORY_LIMIT:]

    await state.update_data(truth_round=asdict(round_data), truth_history=history)

    await callback.message.answer(
        _round_text(topic, round_data),
        reply_markup=truth_game_keyboard(),
        parse_mode="HTML",
    )


@truth_router.callback_query(F.data == TruthCb.CHOOSE_TOPIC)
async def change_topic_menu(
    callback: types.CallbackQuery,
) -> None:
    """Возвращает экран выбора тем."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.answer(
        "Выбери тему викторины:",
        reply_markup=truth_topics_keyboard(),
    )
