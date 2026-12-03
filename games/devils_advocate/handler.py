"""Хендлеры игры «🎭 Адвокат дьявола» (спор на FSM)."""

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.common import append_history, run_with_status, safe_html_with_code
from games.devils_advocate.ai import (
    MAX_ROUNDS,
    DevilCounter,
    DevilVerdict,
    generate_devil_counter,
    generate_devil_verdict,
)
from games.devils_advocate.keyboards import (
    DevilButton,
    DevilCb,
    devil_debating_kb,
    devil_finished_kb,
    devil_menu_kb,
    devil_rules_kb,
)
from services.ai_client import format_model_footer

devils_advocate_router = Router(name="devils_advocate")

# Ключи FSM: тезис игрока, номер раунда, ответы игрока и история реплик спора.
THESIS_KEY = "devil_thesis"
ROUND_NUMBER_KEY = "devil_round_number"
HISTORY_KEY = "devil_history"
REPLIES_KEY = "devil_user_replies"


def _replies_block(user_replies: list[str]) -> str:
    """Блок «Твои ответы» с нумерацией; пустой список — пустая строка."""
    if not user_replies:
        return ""
    lines = [
        f"{num}. {safe_html_with_code(reply)}"
        for num, reply in enumerate(user_replies, start=1)
    ]
    return "💬 <b>Твои ответы:</b>\n" + "\n".join(lines) + "\n\n"


class DevilsAdvocateStates(StatesGroup):
    """Состояния FSM: ждём тезис или реплику в активном споре."""

    waiting_for_thesis = State()
    debating = State()


def _debating_text(
    thesis: str,
    counter: DevilCounter,
    round_number: int,
    user_replies: list[str],
    model_name: str,
) -> str:
    """Текст раунда: тезис, ответы игрока, слабая точка и контр-аргумент."""
    if round_number >= MAX_ROUNDS:
        hint = "<i>Ответь текстом на финальный удар — и я сразу подведу итог спора.</i>"
    else:
        hint = (
            "<i>Ответь текстом — следующий раунд. Спор можно прервать кнопкой "
            f"«{DevilButton.FINISH.text}»</i>"
        )
    return (
        f"🎭 <b>Адвокат дьявола</b> — <b>Раунд {round_number}/{MAX_ROUNDS}</b>\n\n"
        f"🧭 <b>Твой тезис:</b>\n<i>«{safe_html_with_code(thesis)}»</i>\n\n"
        f"{_replies_block(user_replies)}"
        f"🎯 <b>Слабая точка:</b> {safe_html_with_code(counter.weak_point)}\n\n"
        f"😈 <b>Адвокат дьявола:</b>\n{safe_html_with_code(counter.counter)}\n\n"
        f"{hint}"
        f"{format_model_footer(model_name)}"
    )


def _verdict_text(
    thesis: str,
    verdict: DevilVerdict,
    user_replies: list[str],
) -> str:
    """Финальный разбор стойкости позиции игрока со всеми его ответами."""
    return (
        f"🏁 <b>Спор окончен — разбор стойкости.</b>\n\n"
        f"🧭 <b>Твой тезис:</b>\n<i>«{safe_html_with_code(thesis)}»</i>\n\n"
        f"{_replies_block(user_replies)}"
        f"💪 <b>Где звучало твёрдо:</b> {safe_html_with_code(verdict.strong)}\n\n"
        f"⚠️ <b>Где проскочили оправдания:</b> {safe_html_with_code(verdict.weak)}\n\n"
        f"🌿 <b>Сильный, спокойный ответ:</b>\n"
        f"<i>«{safe_html_with_code(verdict.strong_reply)}»</i>"
        f"{format_model_footer(verdict.model_name)}"
    )


def _append_exchange(history: list[str], speaker: str, text: str) -> list[str]:
    """Добавляет реплику спора в историю с лимитом ``HISTORY_LIMIT``."""
    return append_history(history, f"{speaker}: {text}")


def _round_start_keys(thesis: str) -> dict[str, object]:
    """Ключи новой сессии спора: тезис, счётчик раунда и ответы игрока."""
    return {THESIS_KEY: thesis, ROUND_NUMBER_KEY: 1, REPLIES_KEY: []}


def _closed_session_keys() -> dict[str, object]:
    """Сброс только ключей текущего спора: накопительную историю не трогаем."""
    return {THESIS_KEY: "", ROUND_NUMBER_KEY: 0, REPLIES_KEY: []}


WELCOME_TEXT = "🎭 <b>Игра «Адвокат дьявола»</b>\n\nДля начала нажми «▶️ Начать»."
THESIS_PROMPT_TEXT = (
    "✍️ Напиши свой тезис (убеждение или решение) в чат — и я начну атаку"
)


@devils_advocate_router.callback_query(F.data == MainCb.LAB_DEVIL)
async def start_devil(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Вход в игру: короткое приветствие, состояние ставится после «Начать»."""
    await callback.answer()
    await state.set_state(None)
    await state.update_data(_closed_session_keys())
    if isinstance(callback.message, types.Message):
        await callback.message.answer(WELCOME_TEXT, reply_markup=devil_menu_kb())


@devils_advocate_router.callback_query(F.data == DevilCb.START)
async def start_round(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«▶️ Начать»: сбрасываем только прошлый спор и ждём тезис текстом."""
    await callback.answer()
    await state.update_data(_closed_session_keys())
    await state.set_state(DevilsAdvocateStates.waiting_for_thesis)
    if isinstance(callback.message, types.Message):
        await callback.message.answer(THESIS_PROMPT_TEXT)


@devils_advocate_router.callback_query(F.data == DevilCb.RULES)
async def rule_devil(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показ правил игры: состояние ставится строго после «▶️ Начать»."""
    await callback.answer()
    await state.set_state(None)
    if not isinstance(callback.message, types.Message):
        return
    await callback.message.edit_text(
        "🎭 <b>Правила и механика игры «Адвокат дьявола»</b>\n\n"
        "1. <b>Тезис:</b> напиши своё убеждение или решение в чат.\n"
        "2. <b>Три раунда атаки:</b> ИИ-провокатор каждый раунд ищет слабое место "
        "в твоей позиции и бьёт туда холодным контр-аргументом.\n"
        "3. <b>Держи позицию:</b> отвечай текстом, сохраняя убеждение — без "
        "оправданий, извинений и резких уступок.\n"
        "4. <b>Разбор стойкости:</b> после третьего раунда ИИ подведёт итог — где "
        "ты звучал твёрдо, где проскочили оправдания и как ответить сильнее.\n\n"
        f"Спор можно прервать досрочно кнопкой «{DevilButton.FINISH.text}».",
        reply_markup=devil_rules_kb(),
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
            REPLIES_KEY: [],
            HISTORY_KEY: _append_exchange(history, "Адвокат", counter.counter),
        }
    )
    await state.set_state(DevilsAdvocateStates.debating)

    await message.answer(
        _debating_text(
            thesis,
            counter,
            round_number=1,
            user_replies=[],
            model_name=counter.model_name,
        ),
        reply_markup=devil_debating_kb(),
        parse_mode="HTML",
    )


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
    user_replies: list[str] = list(data.get(REPLIES_KEY) or [])
    if not thesis:
        await state.set_state(None)
        await message.answer(
            "Спор устарел. Начни заново из меню игры:",
            reply_markup=devil_menu_kb(),
        )
        return

    history = _append_exchange(history, "Игрок", message.text)
    user_replies = [*user_replies, message.text]
    round_number = int(data.get(ROUND_NUMBER_KEY, 1))
    finished = round_number >= MAX_ROUNDS

    if finished:
        status_message = await message.answer("⏳ Готовлю разбор стойкости...")
        verdict: DevilVerdict = await run_with_status(
            status_message,
            lambda: generate_devil_verdict(thesis=thesis, history=history),
        )
        await state.set_state(None)
        await state.update_data({HISTORY_KEY: history, REPLIES_KEY: user_replies})
        await message.answer(
            _verdict_text(thesis, verdict, user_replies),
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
            REPLIES_KEY: user_replies,
            HISTORY_KEY: _append_exchange(history, "Адвокат", counter.counter),
        }
    )
    await message.answer(
        _debating_text(
            thesis,
            counter,
            round_number=round_number + 1,
            user_replies=user_replies,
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
    user_replies: list[str] = list(data.get(REPLIES_KEY) or [])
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
    await state.update_data(
        {
            HISTORY_KEY: history,
            REPLIES_KEY: user_replies,
            ROUND_NUMBER_KEY: MAX_ROUNDS,
        }
    )
    await callback.message.answer(
        _verdict_text(thesis, verdict, user_replies),
        reply_markup=devil_finished_kb(),
        parse_mode="HTML",
    )
