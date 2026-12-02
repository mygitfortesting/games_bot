"""Хендлеры игры «🎭 Адвокат дьявола» (спор на FSM)."""

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.common import run_with_status, safe_html_with_code
from games.devils_advocate.ai import (
    MAX_ROUNDS,
    DevilCounter,
    DevilVerdict,
    generate_devil_counter,
    generate_devil_verdict,
    generate_random_thesis,
)
from games.devils_advocate.keyboards import (
    DevilButton,
    DevilCb,
    devil_debating_kb,
    devil_finished_kb,
    devil_menu_kb,
)
from services.ai_client import format_model_footer

devils_advocate_router = Router(name="devils_advocate")

# Ключи FSM: тезис игрока, номер раунда и история реплик спора.
THESIS_KEY = "devil_thesis"
ROUND_NUMBER_KEY = "devil_round_number"
HISTORY_KEY = "devil_history"


class DevilsAdvocateStates(StatesGroup):
    """Состояния FSM: ждём тезис или реплику в активном споре."""

    waiting_for_thesis = State()
    debating = State()


def _debating_text(
    thesis: str,
    counter: DevilCounter,
    round_number: int,
    model_name: str,
) -> str:
    """Текст раунда: слабая точка, контр-аргумент и прогресс спора."""
    return (
        f"🎭 <b>Адвокат дьявола</b> — <b>Раунд {round_number}/{MAX_ROUNDS}</b>\n\n"
        f"🧭 <b>Твой тезис:</b>\n<i>«{safe_html_with_code(thesis)}»</i>\n\n"
        f"🎯 <b>Слабая точка:</b> {safe_html_with_code(counter.weak_point)}\n\n"
        f"😈 <b>Адвокат дьявола:</b>\n{safe_html_with_code(counter.counter)}\n\n"
        f"<i>Ответь текстом — следующий раунд. Спор можно прервать кнопкой "
        f"«{DevilButton.FINISH.text}»</i>"
        f"{format_model_footer(model_name)}"
    )


def _verdict_text(thesis: str, verdict: DevilVerdict) -> str:
    """Финальный разбор стойкости позиции игрока."""
    return (
        f"🏁 <b>Спор окончен — разбор стойкости.</b>\n\n"
        f"🧭 <b>Твой тезис:</b>\n<i>«{safe_html_with_code(thesis)}»</i>\n\n"
        f"💪 <b>Где звучало твёрдо:</b> {safe_html_with_code(verdict.strong)}\n\n"
        f"⚠️ <b>Где проскочили оправдания:</b> {safe_html_with_code(verdict.weak)}\n\n"
        f"🌿 <b>Сильный, спокойный ответ:</b>\n"
        f"<i>«{safe_html_with_code(verdict.strong_reply)}»</i>"
        f"{format_model_footer(verdict.model_name)}"
    )


def _append_exchange(history: list[str], speaker: str, text: str) -> list[str]:
    """Добавляет реплику спора в историю и обрезает её до 15 записей."""
    return [*history, f"{speaker}: {text}"][-15:]


WELCOME_TEXT = (
    "🎭 <b>Игра «Адвокат дьявола»</b>.\n\n"
    "Напиши свой тезис в чат — или возьми «🎲 Случайный тезис»."
)


async def _send_welcome(
    callback: types.CallbackQuery,
    state: FSMContext,
) -> None:
    """Сбрасывает прошлый спор и ждёт от игрока новый тезис."""
    await state.clear()
    await state.set_state(DevilsAdvocateStates.waiting_for_thesis)
    if isinstance(callback.message, types.Message):
        await callback.message.answer(WELCOME_TEXT, reply_markup=devil_menu_kb())


@devils_advocate_router.callback_query(F.data == MainCb.LAB_DEVIL)
async def start_devil(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Вход в игру: короткое приветствие и ожидание тезиса игрока."""
    await callback.answer()
    await _send_welcome(callback, state)


@devils_advocate_router.callback_query(F.data == DevilCb.NEW_THESIS)
async def new_thesis(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🔄 Новый тезис»: начинаем новый спор с чистым FSM."""
    await callback.answer()
    await _send_welcome(callback, state)


@devils_advocate_router.callback_query(F.data == DevilCb.RULES)
async def rule_devil(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показ правил игры: сохраняем ожидание тезиса, чтобы игрок мог писать."""
    await callback.answer()
    await state.set_state(DevilsAdvocateStates.waiting_for_thesis)
    if not isinstance(callback.message, types.Message):
        return
    await callback.message.edit_text(
        "🎭 <b>Правила и механика игры «Адвокат дьявола»</b>\n\n"
        "1. <b>Тезис:</b> напиши своё убеждение в чат — или возьми случайный "
        f"кнопкой «{DevilButton.RANDOM_THESIS.text}».\n"
        "2. <b>Три раунда атаки:</b> ИИ-провокатор каждый раунд ищет слабое место "
        "в твоей позиции и бьёт туда холодным контр-аргументом.\n"
        "3. <b>Держи позицию:</b> отвечай текстом, сохраняя убеждение — без "
        "оправданий, извинений и резких уступок.\n"
        "4. <b>Разбор стойкости:</b> после третьего раунда ИИ подведёт итог — где "
        "ты звучал твёрдо, где проскочили оправдания и как ответить сильнее.\n\n"
        f"Спор можно прервать досрочно кнопкой «{DevilButton.FINISH.text}».",
        reply_markup=devil_menu_kb(),
        parse_mode="HTML",
    )


async def _start_debate(
    thesis: str,
    history: list[str],
    message: types.Message,
    state: FSMContext,
) -> None:
    """Запускает раунд 1: тезис уходит адвокату, игрок ждёт контр-аргумент."""
    history = _append_exchange(history, "Тезис игрока", thesis)
    status_message = await message.answer("⏳ Адвокат дьявола ищет слабое место...")
    counter: DevilCounter = await run_with_status(
        status_message,
        lambda: generate_devil_counter(thesis=thesis, history=history),
    )

    await state.update_data(
        {
            THESIS_KEY: thesis,
            ROUND_NUMBER_KEY: 1,
            HISTORY_KEY: _append_exchange(history, "Адвокат", counter.counter),
        }
    )
    await state.set_state(DevilsAdvocateStates.debating)

    await message.answer(
        _debating_text(thesis, counter, round_number=1, model_name=counter.model_name),
        reply_markup=devil_debating_kb(),
        parse_mode="HTML",
    )


@devils_advocate_router.callback_query(F.data == DevilCb.RANDOM_THESIS)
async def random_thesis(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🎲 Случайный тезис»: модель придумывает тезис, спор стартует сразу."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer("⏳ Подбираю случайный тезис...")
    thesis: str = await run_with_status(status_message, generate_random_thesis)
    await _start_debate(thesis, [], callback.message, state)


@devils_advocate_router.message(DevilsAdvocateStates.waiting_for_thesis, F.text)
async def receive_thesis(message: types.Message, state: FSMContext) -> None:
    """Игрок написал свой тезис — начинается раунд 1 спора."""
    if not message.text:
        return
    await _start_debate(message.text, [], message, state)


@devils_advocate_router.message(DevilsAdvocateStates.debating, F.text)
async def receive_reply(message: types.Message, state: FSMContext) -> None:
    """Ответ игрока: следующий раунд или финальный разбор после третьего."""
    if not message.text:
        return

    data = await state.get_data()
    thesis = str(data.get(THESIS_KEY, ""))
    history: list[str] = list(data.get(HISTORY_KEY) or [])
    if not thesis:
        await state.set_state(None)
        await message.answer(
            "Спор устарел. Начни заново из меню игры:",
            reply_markup=devil_menu_kb(),
        )
        return

    history = _append_exchange(history, "Игрок", message.text)
    round_number = int(data.get(ROUND_NUMBER_KEY, 1))
    finished = round_number >= MAX_ROUNDS

    if finished:
        status_message = await message.answer("⏳ Готовлю разбор стойкости...")
        verdict: DevilVerdict = await run_with_status(
            status_message,
            lambda: generate_devil_verdict(thesis=thesis, history=history),
        )
        await state.set_state(None)
        await state.update_data({HISTORY_KEY: history})
        await message.answer(
            _verdict_text(thesis, verdict),
            reply_markup=devil_finished_kb(),
            parse_mode="HTML",
        )
        return

    status_message = await message.answer("⏳ Адвокат дьявола готовит ход...")
    counter: DevilCounter = await run_with_status(
        status_message,
        lambda: generate_devil_counter(thesis=thesis, history=history),
    )
    await state.update_data(
        {
            ROUND_NUMBER_KEY: round_number + 1,
            HISTORY_KEY: _append_exchange(history, "Адвокат", counter.counter),
        }
    )
    await message.answer(
        _debating_text(
            thesis,
            counter,
            round_number=round_number + 1,
            model_name=counter.model_name,
        ),
        reply_markup=devil_debating_kb(),
        parse_mode="HTML",
    )


@devils_advocate_router.callback_query(F.data == DevilCb.FINISH)
async def finish_debate(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🏁 Завершить спор»: досрочный финальный разбор текущего спора."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    thesis = str(data.get(THESIS_KEY, ""))
    history: list[str] = list(data.get(HISTORY_KEY) or [])
    await state.set_state(None)
    if not thesis:
        await callback.message.answer(
            "Спор устарел. Начни заново из меню игры:",
            reply_markup=devil_menu_kb(),
        )
        return

    status_message = await callback.message.answer("⏳ Готовлю разбор стойкости...")
    verdict: DevilVerdict = await run_with_status(
        status_message,
        lambda: generate_devil_verdict(thesis=thesis, history=history),
    )
    await state.update_data({HISTORY_KEY: history, ROUND_NUMBER_KEY: MAX_ROUNDS})
    await callback.message.answer(
        _verdict_text(thesis, verdict),
        reply_markup=devil_finished_kb(),
        parse_mode="HTML",
    )
