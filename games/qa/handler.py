"""Хендлеры игры «🐞 QA по базе знаний» — вопросы по конспекту для QA."""

import random
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.common import append_history, load_history, run_with_status
from games.qa.ai import (
    QaQuestion,
    QaVerdict,
    check_qa_answer,
    generate_qa_question,
    verdict_label,
)
from games.qa.kb_loader import EMPTY_KB_MESSAGE, KbSection, load_kb_sections
from games.qa.keyboards import (
    QaCb,
    qa_finished_kb,
    qa_menu_kb,
    qa_rule_kb,
    qa_solving_kb,
)
from services.ai_client import format_model_footer

qa_router = Router(name="qa")

# Текст сообщения-заглушки, пока модель готовит вопрос по конспекту.
PREPARING_TEXT = "⏳ Изучаю базу знаний и готовлю вопрос..."

# Ключи FSM: текущий раунд, история тем и признак раскрытого эталона.
ROUND_KEY = "qa_round"
HISTORY_KEY = "qa_history"
ANSWER_SHOWN_KEY = "qa_answer_shown"


class QaStates(StatesGroup):
    """Состояния FSM для игры «QA по базе знаний»."""

    answering = State()


def _pick_section(exclude_titles: list[str] | None = None) -> KbSection | None:
    """Выбирает случайный раздел конспекта, которого ещё не было в истории.

    Если все темы уже сыграны (или фильтр их отсёк), берём любой раздел.
    ``None`` — база знаний пуста или не найдена.
    """
    sections = load_kb_sections()
    if not sections:
        return None
    played = set(exclude_titles or [])
    fresh = [section for section in sections if section.title not in played]
    return random.choice(fresh or sections)


async def _ask_question(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Генерирует новый вопрос по случайному разделу базы знаний."""
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    history = load_history(data, HISTORY_KEY)
    section = _pick_section(history)

    if section is None:
        await state.set_state(None)
        await callback.message.answer(
            EMPTY_KB_MESSAGE,
            reply_markup=qa_menu_kb(),
            parse_mode="HTML",
        )
        return

    status_message = await callback.message.answer(PREPARING_TEXT)
    question: QaQuestion = await run_with_status(
        status_message,
        lambda: generate_qa_question(section, exclude_questions=history),
    )

    await state.update_data(
        {
            ROUND_KEY: asdict(question),
            ANSWER_SHOWN_KEY: False,
            HISTORY_KEY: append_history(history, section.title),
        }
    )
    await state.set_state(QaStates.answering)

    await callback.message.answer(
        f"🐞 <b>Вопрос по теме «{question.topic}»</b>\n\n"
        f"{question.question}\n\n"
        "Напиши свой ответ в чат сообщением:"
        f"{format_model_footer(question.model_name)}",
        reply_markup=qa_solving_kb(),
        parse_mode="HTML",
    )


async def _send_reference(
    message: types.Message,
    state: FSMContext,
    round_data: dict,
) -> None:
    """Показывает эталонный разбор и снимает режим ожидания ответа."""
    await state.set_state(None)
    await state.update_data({ANSWER_SHOWN_KEY: True})
    await message.answer(
        f"📖 <b>Эталонный разбор</b>\n\n{round_data.get('answer', '')}",
        reply_markup=qa_finished_kb(),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == MainCb.IT_QA_KB)
async def open_qa(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает стартовый экран игры «QA по базе знаний»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Старый раунд закрываем, историю тем сохраняем: она защищает от повторов.
    await state.update_data({ROUND_KEY: None, ANSWER_SHOWN_KEY: False})
    await state.set_state(None)
    await callback.message.answer(
        "🐞 <b>QA по базе знаний</b>\n\n"
        "Тренажёр собеседования: бот берёт тему из конспекта QA и задаёт "
        "каверзный вопрос или практический кейс по ней.\n\n"
        "Ответь своими словами — ИИ сравнит ответ с эталонным разбором "
        "и подскажет, чего не хватило до уровня Senior QA.",
        reply_markup=qa_menu_kb(),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.RULES)
async def rule_qa(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «QA по базе знаний»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.answer(
        "📜 <b>Правила игры «QA по базе знаний»</b>\n\n"
        "1. <b>Тема:</b> бот случайно выбирает раздел конспекта "
        "и задаёт по нему вопрос или кейс с собеседования.\n"
        "2. <b>Твой ответ:</b> пиши его в чат обычным сообщением, своими словами.\n"
        "3. <b>Оценка:</b> ИИ скажет, верный ответ, частично верный или неверный, "
        "похвалит за точные мысли и дополнит, чего не хватило до Senior QA.\n"
        "4. <b>Эталон:</b> в любой момент можно нажать «📖 Показать эталон», "
        "а потом взять «➡️ Следующий вопрос».",
        reply_markup=qa_rule_kb(),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data.in_({QaCb.START, QaCb.NEXT}))
async def start_qa(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Старт раунда и кнопка «➡️ Следующий вопрос»: новый вопрос в чат."""
    await callback.answer()
    await _ask_question(callback, state)


@qa_router.callback_query(F.data == QaCb.SHOW_ANSWER)
async def show_reference(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает эталонный разбор текущего вопроса."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await callback.message.answer(
            "Вопрос не найден. Запусти новый раунд:",
            reply_markup=qa_finished_kb(),
        )
        return

    await _send_reference(callback.message, state, round_data)


@qa_router.message(QaStates.answering, F.text)
async def process_qa_answer(message: types.Message, state: FSMContext) -> None:
    """Оценивает текстовый ответ игрока по эталонному разбору."""
    if not message.text:
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Вопрос устарел или не найден. Запусти раунд заново:",
            reply_markup=qa_menu_kb(),
        )
        return

    status_message = await message.answer("🔍 Сверяю твой ответ с эталоном...")
    verdict: QaVerdict = await run_with_status(
        status_message,
        lambda: check_qa_answer(
            question=str(round_data.get("question", "")),
            reference_answer=str(round_data.get("answer", "")),
            user_answer=message.text or "",
        ),
    )

    # Ответ разобран: раунд закрыт, но разбор можно открыть кнопкой.
    await state.set_state(None)
    await message.answer(
        f"{verdict_label(verdict)}\n\n"
        f"{verdict.reply}"
        f"{format_model_footer(verdict.model_name)}",
        reply_markup=qa_finished_kb(),
        parse_mode="HTML",
    )
