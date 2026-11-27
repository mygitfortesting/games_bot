"""Хендлеры игры «🕵️ Детективная логика»."""

from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from games.common import (
    append_history,
    load_history,
    run_with_status,
    safe_html_with_code,
)
from games.riddle.ai import RiddleRound, check_riddle_attempt, generate_riddle
from games.riddle.keyboards import (
    RiddleCb,
    riddle_menu_kb,
    riddle_round_kb,
    riddle_solving_kb,
)
from services.ai_client import format_attempts_label, format_model_footer

riddle_router = Router(name="riddle")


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
        "1. <b>Загадка:</b> детектив описывает странную ситуацию или происшествие "
        "с неочевидной развязкой.\n"
        "2. <b>Твоя версия:</b> напиши в чат объяснение, что произошло на самом деле.\n"
        "3. <b>Проверка версии:</b> судья сопоставит твою версию с разгадкой "
        "и засчитает раскрытое дело, только если ты попал в корень. "
        "Подсказок и намёков не будет — только сухой вердикт.\n"
        "4. <b>Разгадка:</b> в любой момент можно сдаться и посмотреть ответ "
        "или сразу начать новое расследование.",
        reply_markup=riddle_round_kb(),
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
    history = load_history(await state.get_data(), "riddle_history")
    round_data: RiddleRound = await run_with_status(
        status_message,
        lambda: generate_riddle(exclude_items=history),
    )
    history = append_history(history, round_data.question)

    await state.update_data(
        riddle_round=asdict(round_data),
        attempts=0,
        riddle_history=history,
    )
    await state.set_state(RiddleStates.solving)

    await callback.message.answer(
        f"🕵️ <b>Дело: «{safe_html_with_code(round_data.title)}»</b>\n\n"
        f"{safe_html_with_code(round_data.question)}\n\n"
        f"<i>Напиши свою версию разгадки в чат сообщением:</i>"
        f"{format_model_footer(round_data.model_name)}",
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
            reply_markup=riddle_round_kb(),
        )
        return

    title = safe_html_with_code(str(riddle_data.get("title", "Дело")))
    answer = safe_html_with_code(str(riddle_data.get("answer", "")))

    await callback.message.edit_text(
        f"🏳️ <b>Дело «{title}» отправлено в архив</b>\n\n"
        f"💡 <b>Каноническая разгадка:</b>\n{answer}",
        reply_markup=riddle_round_kb(),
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
        answer = safe_html_with_code(str(riddle_data.get("answer", "")))
        await message.answer(
            f"🎉 <b>Дело раскрыто!</b> ({format_attempts_label(next_attempts)})\n\n"
            f"{safe_html_with_code(verdict.reply)}\n\n"
            f"💡 <b>Каноническая разгадка:</b>\n{answer}",
            reply_markup=riddle_round_kb(),
            parse_mode="HTML",
        )
    else:
        await state.update_data(attempts=next_attempts)
        await message.answer(
            f"{safe_html_with_code(verdict.reply)}\n\n"
            f"<i>Попытка #{next_attempts}. Попробуй другую версию:</i>",
            reply_markup=riddle_solving_kb(),
            parse_mode="HTML",
        )
