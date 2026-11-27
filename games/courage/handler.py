"""Хендлеры игры «🥷 Тренажёр смелости» (с использованием FSM)."""

from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from games.common import run_with_status, safe_html_with_code
from games.courage.ai import (
    CourageFeedback,
    CourageRound,
    evaluate_courage_reply,
    generate_courage_round,
)
from games.courage.keyboards import (
    CourageCb,
    courage_round_kb,
)
from services.ai_client import format_model_footer

courage_router = Router(name="courage")


# FSM-состояние: бот ждёт от игрока текстовый ответ на реплику клиента.
class CourageStates(StatesGroup):
    """Состояния игрока в «Тренажёре смелости»."""

    waiting_reply = State()


@courage_router.callback_query(F.data == CourageCb.RULES)
async def rule_courage(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return
    await callback.message.edit_text(
        "🥷 <b>Правила и механика «Тренажёра смелости»</b>\n\n"
        "1. <b>Кейс клиента:</b> бот даёт фразу клиента и игровое ограничение.\n"
        "2. <b>Твой ход:</b> напиши в чат свой провокативный ответ текстом, "
        "соблюдая ограничение.\n"
        "3. <b>Разбор супервизора:</b> ИИ раскроет скрытое противоречие клиента "
        "и оценит твою реплику по 3 шкалам: <i>Неожиданность</i>, "
        "<i>Попадание в противоречие</i> и <i>Контакт/дозировка</i>.",
        reply_markup=courage_round_kb(),
        parse_mode="HTML",
    )


# После генерации кейса переводим игрока в состояние waiting_reply:
# теперь обычное текстовое сообщение трактуется как ответ на кейс.
@courage_router.callback_query(F.data == CourageCb.START)
async def start_courage(callback: types.CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer("⏳ Генерирую случай клиента...")
    round_data: CourageRound = await run_with_status(
        status_message, generate_courage_round
    )

    # Сохраняем кейс в память и переводим игрока в режим ожидания текстового ответа
    await state.update_data(courage_round=asdict(round_data))
    await state.set_state(CourageStates.waiting_reply)

    await callback.message.answer(
        f"🥷 <b>Тренажёр смелости</b>\n\n"
        f"🗣 <b>Клиент говорит:</b>\n«{safe_html_with_code(round_data.client_phrase)}»\n\n"
        f"⛔ <b>Ограничение:</b> {safe_html_with_code(round_data.constraint)}\n"
        f"🎯 <b>Задание:</b> {safe_html_with_code(round_data.task)}\n\n"
        f"<i>Напиши свой провокативный ответ сообщением в чат:</i>"
        f"{format_model_footer(round_data.model_name)}",
        reply_markup=courage_round_kb(),
        parse_mode="HTML",
    )


# Ловим только текстовые сообщения в состоянии waiting_reply.
@courage_router.message(CourageStates.waiting_reply, F.text)
async def check_courage_answer(message: types.Message, state: FSMContext) -> None:
    if not message.text:
        return

    data = await state.get_data()
    round_data: dict | None = data.get("courage_round")
    if not round_data:
        # Кейс потерян (FSM очищен) — сбрасываем состояние и просим начать заново.
        await state.set_state(None)
        await message.answer(
            "Кейс устарел. Нажми «Сгенерировать случай», чтобы начать заново.",
            reply_markup=courage_round_kb(),
        )
        return

    user_reply: str = message.text
    status_message = await message.answer("⏳ Супервизор анализирует твой ход...")
    feedback: CourageFeedback = await run_with_status(
        status_message,
        lambda: evaluate_courage_reply(round_data=round_data, user_reply=user_reply),
    )
    # Разбор получен — выводим игрока из FSM-ожидания.
    await state.set_state(None)

    await message.answer(
        f"📊 <b>Оценка супервизора:</b>\n"
        f"• Неожиданность: <b>{feedback.unexpectedness}/10</b>\n"
        f"• Попадание в противоречие: <b>{feedback.contradiction_hit}/10</b>\n"
        f"• Контакт и дозировка: <b>{feedback.contact_dosage}/10</b>\n\n"
        f"🔍 <b>Скрытое противоречие клиента:</b>\n"
        f"{safe_html_with_code(str(round_data['hidden_contradiction']))}\n\n"
        f"💡 <b>Разбор твоей реплики:</b>\n{safe_html_with_code(feedback.review)}\n\n"
        f"🎭 <b>Пример хода в духе Фарелли:</b>\n"
        f"<i>«{safe_html_with_code(feedback.example_reply)}»</i>"
        f"{format_model_footer(feedback.model_name)}",
        reply_markup=courage_round_kb(),
        parse_mode="HTML",
    )
