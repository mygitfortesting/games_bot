"""Хендлеры игры «🧠 Мозгобойня» — паб-квиз без подсказок."""

import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.mozgoboynya.ai import MozgRound, check_mozg_attempt, generate_mozg_round
from games.mozgoboynya.keyboards import (
    MozgCb,
    mozg_finished_kb,
    mozg_menu_kb,
    mozg_rule_kb,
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

# Сколько последних вопросов держим в истории: их ведущий не повторяет.
MOZG_HISTORY_LIMIT = 15


class MozgStates(StatesGroup):
    """Состояния FSM для игры «Мозгобойня»."""

    solving = State()


def _wrong_reply(reply: str, attempt_num: int) -> str:
    """Берёт нейтральный отказ: ответ модели, а если он пуст — из запасного списка."""
    text = reply.strip()
    if text:
        return text
    return FALLBACK_WRONG_REPLIES[(attempt_num - 1) % len(FALLBACK_WRONG_REPLIES)]


def _model_footer(model_name: str) -> str:
    """Аккуратная подпись с названием сработавшей модели (пусто, если неизвестно)."""
    return f"\n\n🤖 <code>{model_name}</code>" if model_name else ""


def _round_text(round_data: MozgRound) -> str:
    """Собирает текст сообщения с вопросом текущего раунда."""
    return (
        f"{round_data.category}\n\n"
        f"<b>Вопрос:</b>\n{round_data.question}\n\n"
        "Напиши свою версию ответа в чат. Подсказок не будет — только чистая логика!"
        f"{_model_footer(round_data.model_name)}"
    )


async def _answer_round[RoundT](
    status_message: types.Message,
    generate: Callable[[], Awaitable[RoundT]],
) -> RoundT:
    """Генерирует раунд и гарантированно убирает плашку «⏳ Готовлю вопрос...».

    Плашка удаляется в ``finally``, поэтому не остаётся висеть даже тогда,
    когда нейросеть вернула ошибку и хендлер упал.
    """
    try:
        return await generate()
    finally:
        # Сообщение могло устареть или уже быть удалённым — это не наш сбой.
        with contextlib.suppress(TelegramBadRequest):
            await status_message.delete()


async def _send_question(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новый вопрос и отправляет его отдельным сообщением.

    История чата не затирается: вопрос приходит через ``.answer(...)``, а
    временное статусное сообщение «⏳ Готовлю вопрос...» удаляется после генерации.
    """
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer(PREPARING_TEXT)

    # История живёт в FSM между раундами игры: новый раунд её не затирает.
    history: list[str] = list((await state.get_data()).get("mozg_history") or [])
    round_data: MozgRound = await _answer_round(
        status_message,
        lambda: generate_mozg_round(exclude_items=history),
    )
    history = [*history, round_data.question][-MOZG_HISTORY_LIMIT:]

    await state.update_data(
        mozg_round=asdict(round_data),
        attempts=0,
        mozg_history=history,
    )
    await state.set_state(MozgStates.solving)

    await callback.message.answer(
        _round_text(round_data),
        reply_markup=mozg_solving_kb(),
        parse_mode="HTML",
    )


@mozg_router.callback_query(F.data == MainCb.LAB_MOZG)
async def open_mozg(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает стартовый экран «Мозгобойни» с описанием и меню."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Новая игра начинается с чистого листа: старый раунд в FSM не нужен,
    # но историю сыгранных вопросов сохраняем ради защиты от повторов.
    await state.update_data(mozg_round=None, attempts=0)
    await callback.message.answer(
        "🧠 <b>Мозгобойня</b>\n\n"
        "Паб-квиз на эрудицию, скрытые связи, «чёрный ящик» и нестандартную логику.\n\n"
        "Ведущий даёт яркий вопрос, а ты пишешь свои версии в чат. "
        "Подсказок не будет — ответ с разбором откроется только при точном "
        "попадании или по кнопке «🏳️ Я сдаюсь».\n\n"
        "Готов пошевелить мозгами?",
        reply_markup=mozg_menu_kb(),
        parse_mode="HTML",
    )


@mozg_router.callback_query(F.data == MozgCb.RULES)
async def rule_mozg(callback: types.CallbackQuery) -> None:
    """Показывает подробные правила «Мозгобойни»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.answer(
        "📜 <b>Правила игры «Мозгобойня»</b>\n\n"
        "1. <b>Форматы вопросов:</b>\n"
        "📦 «Чёрный ящик» — ведущий описывает предмет или понятие, "
        "не называя его.\n"
        "🔗 «Что объединяет?» — несколько фактов с одной скрытой связью.\n"
        "💡 «Логика и эрудиция» — каверзный вопрос на смекалку и ассоциации.\n\n"
        "2. <b>Твой ответ:</b> пиши версию прямо в чат текстом, своими словами.\n"
        "3. <b>Критическое правило:</b> ведущий <b>НЕ даёт подсказок</b>! "
        "При ошибке он лишь скажет, что версия мимо.\n"
        "4. <b>Победа или сдача:</b> точный ответ и интересный разбор откроются, "
        "если ты угадаешь суть ответа или нажмёшь «🏳️ Я сдаюсь».",
        reply_markup=mozg_rule_kb(),
        parse_mode="HTML",
    )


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
        # Победа: сбрасываем FSM и открываем сохранённый ответ с разбором.
        await state.set_state(None)
        await message.answer(
            f"🎉 <b>Точное попадание!</b> (Попыток: {next_attempts})\n\n"
            f"<i>{verdict.reply}</i>\n\n"
            f"✅ <b>Ответ:</b>\n{round_data.get('answer', '')}",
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
