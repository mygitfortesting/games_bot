"""Хендлеры игры «🧊 Детектор манипуляций» (двухшаговый раунд на FSM)."""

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
from games.manipulation.ai import (
    ManipulationReview,
    ManipulationRound,
    evaluate_manipulation_reply,
    generate_manipulation_round,
)
from games.manipulation.keyboards import (
    ManipulationButton,
    ManipulationCallback,
    ManipulationCb,
    manipulation_answers_kb,
    manipulation_replying_kb,
    manipulation_round_kb,
)
from services.ai_client import format_model_footer

manipulation_router = Router(name="manipulation")

# Текст сообщения-заглушки, пока модель придумывает ситуацию.
PREPARING_TEXT = "⏳ Подбираю ситуацию с манипуляцией..."

# Ключи FSM: текущий раунд (со всеми полями модели) и история реплик.
ROUND_KEY = "manipulation_round"
HISTORY_KEY = "manipulation_history"


class ManipulationStates(StatesGroup):
    """Состояния FSM: ждём ответ манипулятору текстом."""

    replying = State()


def _technique(round_data: dict) -> str:
    """Название верного приёма из сохранённого раунда."""
    options: list[str] = round_data.get("options") or []
    index = int(round_data.get("correct_index", 0))
    if 0 <= index < len(options):
        return options[index]
    return ""


def _review_text(review: ManipulationReview) -> str:
    """Текст разбора ответа игрока с ярлыком удержания границ."""
    header = (
        "✅ <b>Границы удержаны!</b>"
        if review.boundaries_kept
        else "⚠️ <b>Тебя втянули в игру манипулятора.</b>"
    )
    return (
        f"{header}\n\n"
        f"🔍 <b>Разбор твоего ответа:</b>\n{safe_html_with_code(review.reply)}\n\n"
        f"🌿 <b>Экологичный ответ:</b>\n"
        f"<i>«{safe_html_with_code(review.example_reply)}»</i>"
        f"{format_model_footer(review.model_name)}"
    )


@manipulation_router.callback_query(F.data == ManipulationCb.RULES)
async def rule_manipulation(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «Детектор манипуляций»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.edit_text(
        "🧊 <b>Правила игры «Детектор манипуляций»</b>\n\n"
        "1. <b>Ситуация:</b> бот описывает живую ситуацию и дословную реплику "
        "манипулятора из быта, работы или личных отношений.\n"
        "2. <b>Шаг 1 — узнай приём:</b> выбери номер (<b>1–4</b>) названия приёма, "
        "который точнее всего описывает реплику.\n"
        "3. <b>Шаг 2 — ответь:</b> напиши в чат свой ответ манипулятору так, чтобы "
        "не провалиться в вину, оправдания или агрессию и удержать границы.\n"
        "4. <b>Разбор:</b> бот оценит твой ход с позиции психолога-переговорщика "
        "и покажет пример экологичного ответа. Пропустить шаг можно кнопкой "
        f"«{ManipulationButton.EXAMPLE.text}».",
        reply_markup=manipulation_round_kb(),
        parse_mode="HTML",
    )


@manipulation_router.callback_query(F.data == ManipulationCb.START)
async def start_manipulation(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новую ситуацию и предлагает выбрать приём (шаг 1)."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # История живёт в FSM между раундами: новый старт её читает, но не затирает.
    history = load_history(await state.get_data(), HISTORY_KEY)
    status_message = await callback.message.answer(PREPARING_TEXT)
    round_data: ManipulationRound = await run_with_status(
        status_message,
        lambda: generate_manipulation_round(exclude_scenarios=history),
    )
    history = append_history(history, round_data.quote)

    await state.update_data({ROUND_KEY: asdict(round_data), HISTORY_KEY: history})
    await state.set_state(None)

    options_text = "\n".join(
        f"<b>{num}.</b> {safe_html_with_code(option)}"
        for num, option in enumerate(round_data.options, start=1)
    )
    await callback.message.answer(
        f"🧊 <b>Детектор манипуляций</b>\n\n"
        f"📍 <b>Ситуация:</b>\n{safe_html_with_code(round_data.context)}\n\n"
        f"🗣 <b>Реплика:</b>\n<i>«{safe_html_with_code(round_data.quote)}»</i>\n\n"
        f"🎭 <b>Какой приём звучит?</b>\n{options_text}\n\n"
        f"<i>Выбери номер приёма:</i>"
        f"{format_model_footer(round_data.model_name)}",
        reply_markup=manipulation_answers_kb(round_data.options),
        parse_mode="HTML",
    )


@manipulation_router.callback_query(ManipulationCallback.filter())
async def check_manipulation_choice(
    callback: types.CallbackQuery,
    callback_data: ManipulationCallback,
    state: FSMContext,
) -> None:
    """Проверяет выбранный приём (шаг 1) и переводит в ожидание ответа."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await callback.message.answer(
            "Раунд устарел. Нажми кнопку, чтобы начать заново:",
            reply_markup=manipulation_round_kb(),
        )
        return

    options: list[str] = round_data.get("options") or []
    choice = callback_data.choice
    correct_index = int(round_data.get("correct_index", 0))
    if not 0 <= choice < len(options):
        await callback.message.answer(
            "Такого варианта нет. Выбери номер приёма заново:",
            reply_markup=manipulation_answers_kb(options),
        )
        return

    if choice == correct_index:
        header = "✅ <b>Верно! Ты распознал приём.</b>"
    else:
        header = (
            "❌ <b>Не совсем.</b> Реплика работает иначе, чем кажется.\n"
            f"Верный приём — <b>{safe_html_with_code(options[correct_index])}</b>."
        )

    await state.set_state(ManipulationStates.replying)
    await callback.message.answer(
        f"{header}\n\n"
        f"🧠 <b>Как работает приём:</b>\n"
        f"{safe_html_with_code(round_data.get('explanation', ''))}\n\n"
        f"✍️ <b>Теперь твой ход:</b> напиши ответ манипулятору в чат — так, "
        f"чтобы удержать границы без вины, оправданий и агрессии. "
        f"Пропустить шаг можно кнопкой «{ManipulationButton.EXAMPLE.text}»:",
        reply_markup=manipulation_replying_kb(),
        parse_mode="HTML",
    )


async def _send_review(message: types.Message, review: ManipulationReview) -> None:
    """Показывает разбор ответа игрока."""
    await message.answer(
        _review_text(review),
        reply_markup=manipulation_round_kb(),
        parse_mode="HTML",
    )


@manipulation_router.callback_query(F.data == ManipulationCb.EXAMPLE)
async def show_example(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«📖 Пример ответа»: пропуск шага ответа с показом эталона."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    await state.set_state(None)
    if not round_data:
        await callback.message.answer(
            "Раунд устарел. Нажми кнопку, чтобы начать заново:",
            reply_markup=manipulation_round_kb(),
        )
        return

    await callback.message.answer(
        f"🌿 <b>Пример экологичного ответа:</b>\n"
        f"<i>«{safe_html_with_code(round_data.get('healthy_reply', ''))}»</i>"
        f"{format_model_footer(str(round_data.get('model_name', '')))}",
        reply_markup=manipulation_round_kb(),
        parse_mode="HTML",
    )


@manipulation_router.message(ManipulationStates.replying, F.text)
async def process_manipulation_reply(message: types.Message, state: FSMContext) -> None:
    """Шаг 2: оценивает ответ игрока манипулятору у психолога-переговорщика."""
    if not message.text:
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Раунд устарел. Нажми кнопку, чтобы начать заново:",
            reply_markup=manipulation_round_kb(),
        )
        return

    status_message = await message.answer("🔍 Разбираю твой ответ...")
    review: ManipulationReview = await run_with_status(
        status_message,
        lambda: evaluate_manipulation_reply(
            quote=str(round_data.get("quote", "")),
            technique=_technique(round_data),
            healthy_reply=str(round_data.get("healthy_reply", "")),
            user_reply=message.text or "",
        ),
    )

    await state.set_state(None)
    await _send_review(message, review)
