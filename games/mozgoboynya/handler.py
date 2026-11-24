"""Хендлеры игры «🧠 Мозгобойня» — паб-квиз без подсказок."""

import logging
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.mozgoboynya.ai import MozgRound, check_mozg_attempt, generate_mozg_round
from games.mozgoboynya.keyboards import (
    MozgCb,
    mozg_finished_kb,
    mozg_solving_kb,
)

logger = logging.getLogger(__name__)

mozg_router = Router(name="mozgoboynya")

# Текст сообщения-заглушки, пока модель придумывает вопрос.
PREPARING_TEXT = "⏳ Готовлю вопрос..."

# Нейтральные отказы без подсказок: используем, если модель вернула пустой текст.
FALLBACK_WRONG_REPLIES: tuple[str, ...] = (
    "❌ Неверно, думай дальше",
    "Пока мимо — попробуй другую версию",
    "❌ Мимо. Ещё одна мысль?",
)


class MozgStates(StatesGroup):
    """Состояния FSM для игры «Мозгобойня»."""

    solving = State()


def _wrong_reply(reply: str, attempt_num: int) -> str:
    """Берёт нейтральный отказ: ответ модели, а если он пуст — из запасного списка."""
    text = reply.strip()
    if text:
        return text
    return FALLBACK_WRONG_REPLIES[(attempt_num - 1) % len(FALLBACK_WRONG_REPLIES)]


def _round_text(round_data: MozgRound) -> str:
    """Собирает текст сообщения с вопросом текущего раунда."""
    return (
        f"{round_data.category}\n\n"
        f"<b>Вопрос:</b>\n{round_data.question}\n\n"
        "Напиши свою версию ответа в чат. Подсказок не будет — только чистая логика!"
    )


async def _send_question(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новый вопрос и отправляет его отдельным сообщением.

    История чата не затирается: вопрос приходит через ``.answer(...)``, а
    временное статусное сообщение «⏳ Готовлю вопрос...» удаляется после генерации.
    """
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer(PREPARING_TEXT)
    round_data: MozgRound = await generate_mozg_round()

    await state.update_data(mozg_round=asdict(round_data), attempts=0)
    await state.set_state(MozgStates.solving)

    await status_message.delete()
    await callback.message.answer(
        _round_text(round_data),
        reply_markup=mozg_solving_kb(),
        parse_mode="HTML",
    )


@mozg_router.callback_query(F.data == MainCb.LAB_MOZG)
async def open_mozg(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает игру из меню: новый вопрос сразу, без промежуточного экрана."""
    await callback.answer()
    await _send_question(callback, state)


@mozg_router.callback_query(F.data == MozgCb.START)
async def start_mozg(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Старт раунда и кнопка «➡️ Следующий вопрос»: новый вопрос в чат."""
    await callback.answer()
    await _send_question(callback, state)


@mozg_router.callback_query(F.data == MozgCb.GIVE_UP)
async def give_up_mozg(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Сдача: раскрывает ответ с разбором и сбрасывает состояние FSM."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await state.set_state(None)
    data = await state.get_data()
    round_data: dict | None = data.get("mozg_round")
    attempts: int = int(data.get("attempts", 0))

    if not round_data:
        await callback.message.answer(
            "Вопрос не найден. Начни новый раунд:",
            reply_markup=mozg_finished_kb(),
        )
        return

    await callback.message.answer(
        f"🏳️ <b>Сдаёшься!</b> Ведущий открывает карточку с ответом.\n\n"
        f"✅ <b>Ответ:</b>\n{round_data.get('answer', '')}\n\n"
        f"<i>Версий потрачено: {attempts}</i>",
        reply_markup=mozg_finished_kb(),
        parse_mode="HTML",
    )


@mozg_router.message(MozgStates.solving, F.text)
async def process_mozg_guess(message: types.Message, state: FSMContext) -> None:
    """Проверяет текстовую версию игрока: без подсказок, только вердикт."""
    if not message.text:
        return

    data = await state.get_data()
    round_data: dict | None = data.get("mozg_round")
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Вопрос устарел или не найден. Запусти раунд заново:",
            reply_markup=mozg_finished_kb(),
        )
        return

    current_attempts: int = int(data.get("attempts", 0))
    next_attempts = current_attempts + 1

    verdict = await check_mozg_attempt(
        round_data=round_data,
        user_guess=message.text,
        attempt_num=next_attempts,
    )

    if verdict.is_correct:
        # Победа: сбрасываем FSM и открываем ответ с разбором.
        await state.set_state(None)
        await message.answer(
            f"🎉 <b>Точное попадание!</b> (Попыток: {next_attempts})\n\n"
            f"✅ <b>Ответ:</b>\n{round_data.get('answer', '')}\n\n"
            f"{verdict.reply}",
            reply_markup=mozg_finished_kb(),
            parse_mode="HTML",
        )
        return

    # Неверно: только нейтральный отказ, ни единой детали ответа.
    await state.update_data(attempts=next_attempts)
    await message.answer(
        f"{_wrong_reply(verdict.reply, next_attempts)}\n\n"
        f"<i>Попытка #{next_attempts}.</i>",
        reply_markup=mozg_solving_kb(),
        parse_mode="HTML",
    )
