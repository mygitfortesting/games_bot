"""Хендлеры игры «🐞 QA по базе знаний» — вопросы по конспекту для QA."""

import random
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import ItLevelCallback, MainCb
from games.common import (
    NO_SAVE_CHAT_TEXT,
    ItLevel,
    append_history,
    edit_or_send,
    get_it_level,
    is_admin,
    load_history,
    run_with_status,
    safe_html_with_code,
    save_card_body,
    save_card_to_channel,
    set_it_level,
    topic_from_number,
    topics_text,
)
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
    qa_topics_kb,
)
from services.ai_client import format_model_footer

qa_router = Router(name="qa")

# Текст сообщения-заглушки, пока модель готовит вопрос по конспекту.
PREPARING_TEXT = "⏳ Изучаю базу знаний и готовлю вопрос..."

# Ключи FSM: текущий раунд, история тем, признак раскрытого эталона и последний разбор.
ROUND_KEY = "qa_round"
HISTORY_KEY = "qa_history"
ANSWER_SHOWN_KEY = "qa_answer_shown"
REVIEW_KEY = "qa_last_review"
# Флаг отправленной карточки копилки: повторный клик её не дублирует.
SAVED_KEY = "qa_card_saved"
# Список названий тем в том же порядке, в каком они показаны кнопками-номерами.
TOPICS_KEY = "qa_topics_list"
# Закреплённая тема: пока она задана, «➡️ Ещё по теме» спрашивает тот же раздел.
PINNED_TOPIC_KEY = "qa_pinned_topic"
# История заданных вопросов: не даёт повторяться внутри закреплённой темы.
QUESTIONS_HISTORY_KEY = "qa_question_history"

# Тег первой строки карточки: по нему удобно искать вопросы копилки в канале.
# К тегу добавляется короткая метка уровня: «#qa_база · Middle».
SAVE_CARD_TAG = "#qa_база"

# Подпись списка тем и подсказка «введи номер» — общие для QA и чат-тренажёров.
TOPICS_TITLE = "📚 <b>Темы тренажёра</b>"
TOPICS_HINT = "✍️ <b>Введи номер темы в чат (от 1 до {total}):</b>"


class QaStates(StatesGroup):
    """Состояния FSM для игры «QA по базе знаний»."""

    answering = State()
    choosing_topic = State()


def _menu_text(level: ItLevel) -> str:
    """Стартовая карточка игры с выбранным уровнем сложности."""
    return (
        f"🐞 <b>QA по базе знаний</b>: {level.label}\n\n"
        "Тренажёр собеседования: бот берёт тему из конспекта QA и задаёт "
        "каверзный вопрос или практический кейс по ней.\n\n"
        "«🎲 По всей базе» — случайная тема, «📚 Выбрать тему» — тренировка "
        "по выбранному разделу с продолжением «➡️ Ещё по теме».\n\n"
        "Ответь своими словами — ИИ сравнит ответ с эталонным разбором "
        "и подскажет, чего не хватило."
    )


def _save_card(round_data: dict, last_review: str, level: ItLevel) -> str:
    """Собирает HTML-карточку вопроса для отправки в канал-копилку.

    Тексты от LLM проходят через ``safe_html_with_code``: символы ``<`` и ``>``
    в условиях не должны ломать HTML-разметку карточки.
    """
    lines = (
        f"🐞 <b>Тема:</b> {safe_html_with_code(str(round_data.get('topic', '')))}",
        "",
        "❓ <b>Вопрос:</b>",
        safe_html_with_code(str(round_data.get("question", ""))),
        "",
        "📖 <b>Эталонный разбор:</b>",
        safe_html_with_code(str(round_data.get("answer", ""))),
    )
    return save_card_body(f"{SAVE_CARD_TAG} · {level.tag}", lines, last_review)


def _question_text(question: QaQuestion, level: ItLevel) -> str:
    """Карточка раунда: тема, уровень, вопрос и приглашение ответить."""
    return (
        f"🐞 <b>Вопрос по теме:</b> «{safe_html_with_code(question.topic)}»\n"
        f"🎯 <b>Уровень:</b> {level.label}\n\n"
        f"{safe_html_with_code(question.question)}\n\n"
        f"<b>Напиши свой ответ в чат сообщением </b>"
        f"{format_model_footer(question.model_name)}"
    )


def _review_text(verdict: QaVerdict, round_data: dict) -> str:
    """Вердикт проверки вместе с эталонным разбором."""
    reference = safe_html_with_code(str(round_data.get("answer", "")))
    return (
        f"{verdict_label(verdict)}\n\n"
        f"{safe_html_with_code(verdict.reply)}\n\n"
        f"📖 <b>Эталонный разбор:</b>\n{reference}"
        f"{format_model_footer(verdict.model_name)}"
    )


async def _current_level(state: FSMContext) -> ItLevel:
    """Уровень сложности из FSM (Middle, если игрок ещё не выбирал)."""
    return get_it_level(await state.get_data())


async def _ask_question(
    message: types.Message,
    state: FSMContext,
    section: KbSection | None = None,
) -> None:
    """Генерирует вопрос по разделу конспекта и переводит в режим ответа.

    ``section=None`` — случайный раздел базы знаний (если база пуста,
    игрок получает ``EMPTY_KB_MESSAGE`` и раунд не стартует).
    """
    data = await state.get_data()
    level = get_it_level(data)
    history = load_history(data, HISTORY_KEY)
    asked = load_history(data, QUESTIONS_HISTORY_KEY)

    if section is None:
        sections = load_kb_sections()
        if not sections:
            await message.answer(EMPTY_KB_MESSAGE, parse_mode="HTML")
            return
        section = random.choice(sections)

    status_message = await message.answer(PREPARING_TEXT)
    question: QaQuestion = await run_with_status(
        status_message,
        lambda: generate_qa_question(section, exclude_questions=asked, level=level),
    )

    await state.update_data(
        {
            ROUND_KEY: asdict(question),
            ANSWER_SHOWN_KEY: False,
            REVIEW_KEY: "",
            SAVED_KEY: False,
            HISTORY_KEY: append_history(history, question.question),
            QUESTIONS_HISTORY_KEY: append_history(asked, question.question),
        }
    )
    await state.set_state(QaStates.answering)

    in_topic = bool(data.get(PINNED_TOPIC_KEY))
    await message.answer(
        _question_text(question, level),
        reply_markup=qa_solving_kb(in_topic=in_topic),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == MainCb.IT_QA_KB)
async def open_qa(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает стартовый экран игры «QA по базе знаний»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Старый раунд закрываем, историю вопросов и уровень сложности сохраняем.
    await state.update_data({ROUND_KEY: None, ANSWER_SHOWN_KEY: False})
    await state.set_state(None)
    level = await _current_level(state)
    await callback.message.answer(
        _menu_text(level),
        reply_markup=qa_menu_kb(level),
        parse_mode="HTML",
    )


@qa_router.callback_query(ItLevelCallback.filter(F.scope == "qa"))
async def switch_qa_level(
    callback: types.CallbackQuery,
    callback_data: ItLevelCallback,
    state: FSMContext,
) -> None:
    """Переключает уровень сложности в меню QA и перерисовывает стартовую карточку."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    level = callback_data.level
    await set_it_level(state, level)
    await edit_or_send(
        callback.message,
        _menu_text(level),
        qa_menu_kb(level),
    )


@qa_router.callback_query(F.data == QaCb.RULES)
async def rule_qa(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «QA по базе знаний»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.edit_text(
        "📜 <b>Правила игры «QA по базе знаний»</b>\n\n"
        "1. <b>Тема:</b> бот берёт случайный раздел конспекта QA или раздел, "
        "который ты выбрал сам.\n"
        "2. <b>Вопрос:</b> это каверзный вопрос с собеседования или практический "
        "кейс по материалу раздела.\n"
        "3. <b>Твой ответ:</b> пиши своими словами в чат сообщением — оценивается "
        "понимание, а не дословное совпадение.\n"
        "4. <b>Оценка:</b> ИИ сравнит ответ с эталонным разбором и покажет, "
        "чего не хватило до уровня сложности (🟢 Junior / 🟡 Middle / 🔴 Senior).\n"
        "5. <b>Эталон:</b> до ответа его можно открыть кнопкой «📖 Показать эталон», "
        "а в закреплённой теме — продолжить кнопкой «➡️ Ещё по теме».",
        reply_markup=qa_rule_kb(),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.START)
async def start_qa(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🎲 По всей базе»: сбрасывает закреплённую тему и берёт случайный раздел."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_question(callback.message, state)


@qa_router.callback_query(F.data == QaCb.NEXT)
async def next_qa_question(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«➡️ Ещё по теме»: новый вопрос в закреплённом разделе или случайный."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    pinned = (await state.get_data()).get(PINNED_TOPIC_KEY)
    sections = load_kb_sections()
    if not sections:
        await state.update_data({PINNED_TOPIC_KEY: None})
        await callback.message.answer(EMPTY_KB_MESSAGE, parse_mode="HTML")
        return
    section = next((item for item in sections if item.title == pinned), None)
    await _ask_question(callback.message, state, section)


@qa_router.callback_query(F.data == QaCb.TOPICS)
async def choose_topic(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает нумерованный список разделов и ждёт номер в чате."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    titles = [section.title for section in load_kb_sections()]
    if not titles:
        await state.set_state(None)
        await callback.message.answer(EMPTY_KB_MESSAGE, parse_mode="HTML")
        return

    # Список фиксируем в FSM: по нему введённый номер превращается в раздел.
    await state.update_data({TOPICS_KEY: titles})
    await state.set_state(QaStates.choosing_topic)
    await callback.message.answer(
        f"{topics_text(titles, TOPICS_TITLE)}\n\n"
        f"{TOPICS_HINT.format(total=len(titles))}",
        reply_markup=qa_topics_kb(),
        parse_mode="HTML",
    )


@qa_router.message(QaStates.choosing_topic, F.text)
async def start_topic_question(message: types.Message, state: FSMContext) -> None:
    """Запускает вопрос по теме, номер которой игрок ввёл в чат."""
    titles = load_history(await state.get_data(), TOPICS_KEY)
    sections = load_kb_sections()
    chosen = topic_from_number(
        message.text or "",
        titles,
        {section.title for section in sections},
    )
    if chosen is None:
        await message.answer(
            f"<b>Введи номер темы числом от 1 до {len(titles)} "
            "или выбери кнопку ниже:</b>",
            reply_markup=qa_topics_kb(),
            parse_mode="HTML",
        )
        return

    section = next(item for item in sections if item.title == chosen)
    # Тема закрепляется: «➡️ Ещё по теме» продолжит именно её.
    await state.update_data({PINNED_TOPIC_KEY: chosen})
    await _ask_question(message, state, section)


async def _show_reference(
    message: types.Message,
    state: FSMContext,
    round_data: dict,
    user_id: int | None,
) -> None:
    """Показывает эталон и снимает режим ожидания ответа."""
    await state.set_state(None)
    await state.update_data({ANSWER_SHOWN_KEY: True})
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    answer = safe_html_with_code(str(round_data.get("answer", "")))
    model_name = str(round_data.get("model_name", ""))
    await message.answer(
        f"📖 <b>Эталонный разбор:</b>\n\n{answer}{format_model_footer(model_name)}",
        reply_markup=qa_finished_kb(
            can_save=is_admin(user_id),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.SHOW_ANSWER)
async def show_reference(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает эталон текущего вопроса."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await callback.message.answer(
            "Вопрос не найден. Запусти новый:",
            reply_markup=qa_finished_kb(),
        )
        return

    user = callback.from_user
    await _show_reference(
        callback.message,
        state,
        round_data,
        user.id if user else None,
    )


@qa_router.message(QaStates.answering, F.text)
async def process_qa_answer(message: types.Message, state: FSMContext) -> None:
    """Оценивает текстовый ответ игрока и всегда показывает эталон."""
    if not message.text:
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Вопрос устарел или не найден. Запусти новый:",
            reply_markup=qa_menu_kb(await _current_level(state)),
        )
        return

    level = await _current_level(state)
    status_message = await message.answer("🔍 Проверяю твой ответ...")
    verdict: QaVerdict = await run_with_status(
        status_message,
        lambda: check_qa_answer(
            question=str(round_data.get("question", "")),
            reference_answer=str(round_data.get("answer", "")),
            user_answer=message.text or "",
            level=level,
        ),
    )

    # Ответ разобран: раунд закрыт, эталон уже показан игроку.
    # Разбор держим в FSM — владелец может отправить его в копилку.
    await state.set_state(None)
    await state.update_data({REVIEW_KEY: verdict.reply, ANSWER_SHOWN_KEY: True})
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    user = message.from_user
    await message.answer(
        _review_text(verdict, round_data),
        reply_markup=qa_finished_kb(
            can_save=is_admin(user.id if user else None),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.SAVE)
async def save_qa_card(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Отправляет вопрос и разбор в приватный канал-копилку (только владелец)."""
    data = await state.get_data()
    round_data: dict | None = data.get(ROUND_KEY)
    card = (
        _save_card(round_data, str(data.get(REVIEW_KEY, "")), get_it_level(data))
        if round_data
        else None
    )
    await save_card_to_channel(
        callback,
        state,
        card,
        qa_finished_kb,
        in_topic=bool(data.get(PINNED_TOPIC_KEY)),
        saved_key=SAVED_KEY,
    )


__all__ = [
    "ANSWER_SHOWN_KEY",
    "HISTORY_KEY",
    "NO_SAVE_CHAT_TEXT",
    "PINNED_TOPIC_KEY",
    "PREPARING_TEXT",
    "QUESTIONS_HISTORY_KEY",
    "REVIEW_KEY",
    "ROUND_KEY",
    "SAVE_CARD_TAG",
    "TOPICS_KEY",
    "QaStates",
    "qa_router",
    "process_qa_answer",
    "save_qa_card",
]
