"""Хендлеры игры «🗝 Загадки Старца Фура»."""

from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from games.fort.ai import FortRound, check_fort_attempt, generate_fort_riddle
from games.fort.keyboards import (
    FortCb,
    fort_finished_kb,
    fort_menu_kb,
    fort_rule_kb,
    fort_solving_kb,
)

fort_router = Router(name="fort")


class FortStates(StatesGroup):
    """Состояния FSM для игры «Загадки Старца Фура»."""

    solving = State()


@fort_router.callback_query(F.data == FortCb.RULES)
async def rule_fort(callback: types.CallbackQuery) -> None:
    """Показывает правила игры Старца Фура."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.edit_text(
        "🗝 <b>Правила игры «Загадки Старца Фура»</b>\n\n"
        "1. <b>Башня форта:</b> старец загадывает поэтичную образную загадку "
        "на ассоциации, природные явления или простые вещи.\n"
        "2. <b>Твой ответ:</b> пиши свои догадки прямо в чат текстом.\n"
        "3. <b>Критическое правило:</b> старец суров и <b>НЕ даёт подсказок</b>! "
        "При ошибке он лишь скажет, что ответ мимо.\n"
        "4. <b>Победа или сдача:</b> разгадка откроется, если ты точно угадаешь "
        "загаданное слово или нажмёшь «🏳️ Я сдаюсь».",
        reply_markup=fort_rule_kb(),
        parse_mode="HTML",
    )


@fort_router.callback_query(F.data == FortCb.START)
async def start_fort(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новую загадку Старца Фура и переводит в режим отгадывания."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer(
        "⏳ Старец Фура открывает старинный фолиант..."
    )
    round_data: FortRound = await generate_fort_riddle()

    await state.update_data(
        fort_round=asdict(round_data),
        attempts=0,
    )
    await state.set_state(FortStates.solving)

    await status_message.delete()
    await callback.message.answer(
        f"🗝 <b>Загадка Старца Фура:</b>\n\n"
        f"<i>«{round_data.riddle}»</i>\n\n"
        f"Напиши свою отгадку в чат сообщением:",
        reply_markup=fort_solving_kb(),
        parse_mode="HTML",
    )


@fort_router.callback_query(F.data == FortCb.GIVE_UP)
async def give_up_fort(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Сдаться: показывает канонический ответ и сбрасывает состояние FSM."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await state.set_state(None)
    data = await state.get_data()
    fort_data: dict | None = data.get("fort_round")

    if not fort_data:
        await callback.message.edit_text(
            "Загадка не найдена. Начни новую игру:",
            reply_markup=fort_finished_kb(),
        )
        return

    answer = fort_data.get("answer", "")

    await callback.message.edit_text(
        f"🏳️ <b>Старец Фура закрывает сундук с ключом</b>\n\n"
        f"💡 <b>Разгадка:</b>\n{answer}",
        reply_markup=fort_finished_kb(),
        parse_mode="HTML",
    )


@fort_router.message(FortStates.solving, F.text)
async def process_fort_guess(message: types.Message, state: FSMContext) -> None:
    """Проверяет текстовый ответ игрока через языковую модель."""
    if not message.text:
        return

    data = await state.get_data()
    fort_data: dict | None = data.get("fort_round")
    if not fort_data:
        await state.set_state(None)
        await message.answer(
            "Загадка устарела или не найдена. Войди в башню заново:",
            reply_markup=fort_menu_kb(),
        )
        return

    current_attempts: int = int(data.get("attempts", 0))
    next_attempts = current_attempts + 1

    verdict = await check_fort_attempt(
        round_data=fort_data,
        user_guess=message.text,
        attempt_num=next_attempts,
    )

    if verdict.is_correct:
        await state.set_state(None)
        await message.answer(
            f"🎉 <b>Ключ от башни твой!</b> (Попыток: {next_attempts})\n\n"
            f"{verdict.reply}",
            reply_markup=fort_finished_kb(),
            parse_mode="HTML",
        )
    else:
        await state.update_data(attempts=next_attempts)
        await message.answer(
            f"{verdict.reply}\n\n"
            f"<i>Попытка #{next_attempts}. Попробуй другую версию:</i>",
            reply_markup=fort_solving_kb(),
            parse_mode="HTML",
        )
