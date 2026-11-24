"""Хендлеры игры «🕵️ Детективная логика»."""

import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from games.riddle.ai import RiddleRound, check_riddle_attempt, generate_riddle
from games.riddle.keyboards import (
    RiddleCb,
    riddle_finished_kb,
    riddle_menu_kb,
    riddle_rule_kb,
    riddle_solving_kb,
)

riddle_router = Router(name="riddle")

# Сколько последних загадок держим в истории: их детектив не повторяет.
RIDDLE_HISTORY_LIMIT = 15


def _model_footer(model_name: str) -> str:
    """Аккуратная подпись с названием сработавшей модели (пусто, если неизвестно)."""
    return f"\n\n🤖 <code>{model_name}</code>" if model_name else ""


async def _answer_round[RoundT](
    status_message: types.Message,
    generate: Callable[[], Awaitable[RoundT]],
) -> RoundT:
    """Генерирует раунд и гарантированно убирает статусную плашку «⏳».

    Плашка удаляется в ``finally``, поэтому не остаётся висеть даже тогда,
    когда нейросеть вернула ошибку и хендлер упал.
    """
    try:
        return await generate()
    finally:
        # Сообщение могло устареть или уже быть удалённым — это не наш сбой.
        with contextlib.suppress(TelegramBadRequest):
            await status_message.delete()


class RiddleStates(StatesGroup):
    """Состояния FSM для игры «Детективная логика»."""

    solving = State()


@riddle_router.callback_query(F.data == RiddleCb.RULES)
async def rule_riddle(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «Детективная логика»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.edit_text(
        "🕵️ <b>Правила игры «Детективная логика»</b>\n\n"
        "1. <b>Материалы дела:</b> бот загадывает детективную или логическую загадку "
        "с неочевидной, но железной логической развязкой.\n"
        "2. <b>Версия следствия:</b> пиши свои догадки прямо в чат текстом.\n"
        "3. <b>Критическое правило:</b> бот <b>НЕ даёт подсказок и наводок</b>! "
        "При неверной версии он лишь скажет, что ответ мимо.\n"
        "4. <b>Финал:</b> полный разбор откроется только тогда, когда ты назовёшь "
        "точную причину, либо нажмёшь кнопку «🏳️ Показать ответ».",
        reply_markup=riddle_rule_kb(),
        parse_mode="HTML",
    )


@riddle_router.callback_query(F.data == RiddleCb.START)
async def start_riddle(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новую загадку и переводит пользователя в режим отгадывания."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer(
        "⏳ Детектив изучает материалы дела..."
    )

    # История живёт в FSM между раундами игры: новый старт её не затирает.
    history: list[str] = list((await state.get_data()).get("riddle_history") or [])
    round_data: RiddleRound = await _answer_round(
        status_message,
        lambda: generate_riddle(exclude_items=history),
    )
    history = [*history, round_data.question][-RIDDLE_HISTORY_LIMIT:]

    await state.update_data(
        riddle_round=asdict(round_data),
        attempts=0,
        riddle_history=history,
    )
    await state.set_state(RiddleStates.solving)

    await callback.message.answer(
        f"🕵️ <b>Дело: «{round_data.title}»</b>\n\n"
        f"{round_data.question}\n\n"
        f"<i>Напиши свою версию разгадки в чат сообщением:</i>"
        f"{_model_footer(round_data.model_name)}",
        reply_markup=riddle_solving_kb(),
        parse_mode="HTML",
    )


@riddle_router.callback_query(F.data == RiddleCb.GIVE_UP)
async def give_up_riddle(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Сдаться: показывает канонический ответ и сбрасывает состояние FSM."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await state.set_state(None)
    data = await state.get_data()
    riddle_data: dict | None = data.get("riddle_round")

    if not riddle_data:
        await callback.message.edit_text(
            "Дело уже закрыто. Начни новое расследование!",
            reply_markup=riddle_finished_kb(),
        )
        return

    title = riddle_data.get("title", "Дело")
    answer = riddle_data.get("answer", "")

    await callback.message.edit_text(
        f"🏳️ <b>Дело «{title}» отправлено в архив</b>\n\n"
        f"💡 <b>Каноническая разгадка:</b>\n{answer}",
        reply_markup=riddle_finished_kb(),
        parse_mode="HTML",
    )


@riddle_router.message(RiddleStates.solving, F.text)
async def process_riddle_guess(message: types.Message, state: FSMContext) -> None:
    """Проверяет текстовую версию игрока через языковую модель."""
    if not message.text:
        return

    data = await state.get_data()
    riddle_data: dict | None = data.get("riddle_round")
    if not riddle_data:
        await state.set_state(None)
        await message.answer(
            "Дело не найдено или устарело. Начни новое расследование:",
            reply_markup=riddle_menu_kb(),
        )
        return

    current_attempts: int = int(data.get("attempts", 0))
    next_attempts = current_attempts + 1

    verdict = await check_riddle_attempt(
        riddle=riddle_data,
        user_guess=message.text,
        attempt_num=next_attempts,
    )

    if verdict.is_correct:
        await state.set_state(None)
        await message.answer(
            f"🎉 <b>Дело раскрыто!</b> (Попыток: {next_attempts})\n\n"
            f"{verdict.reply}\n\n"
            f"💡 <b>Каноническая разгадка:</b>\n{riddle_data.get('answer', '')}",
            reply_markup=riddle_finished_kb(),
            parse_mode="HTML",
        )
    else:
        await state.update_data(attempts=next_attempts)
        await message.answer(
            f"{verdict.reply}\n\n"
            f"<i>Попытка #{next_attempts}. Попробуй другую версию:</i>",
            reply_markup=riddle_solving_kb(),
            parse_mode="HTML",
        )
