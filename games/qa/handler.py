"""Хендлеры игры «🐞 QA по базе знаний» — вопросы по конспекту для QA."""

import contextlib
import html
import os
import random
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import MainCb
from games.common import (
    append_history,
    load_history,
    run_with_status,
    safe_html_with_code,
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
    QaTopicCallback,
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
# Список названий тем в том же порядке, в каком они показаны кнопками-номерами.
TOPICS_KEY = "qa_topics_list"
# Закреплённая тема: пока она задана, «➡️ Ещё по теме» спрашивает тот же раздел.
PINNED_TOPIC_KEY = "qa_pinned_topic"
# История заданных вопросов: не даёт повторяться внутри закреплённой темы.
QUESTIONS_HISTORY_KEY = "qa_question_history"

# Отказ, если не задан канал для сохранения карточек.
NO_SAVE_CHAT_TEXT = (
    "Не задан QA_SAVE_CHAT_ID или LOG_CHAT_ID — сохранять карточки некуда"
)
# Тег первой строки карточки: по нему удобно искать вопросы копилки в канале.
SAVE_CARD_TAG = "#qa_база"


def _is_admin(user_id: int | None) -> bool:
    """Правда ли, что нажал владелец бота (сравнение с ``ADMIN_ID``)."""
    admin_id = os.getenv("ADMIN_ID", "").strip()
    return bool(admin_id) and user_id is not None and str(user_id) == admin_id


def _save_chat_id() -> str:
    """ID канала для копилки: отдельный ``QA_SAVE_CHAT_ID`` или ``LOG_CHAT_ID``."""
    return (os.getenv("QA_SAVE_CHAT_ID") or os.getenv("LOG_CHAT_ID") or "").strip()


def _save_card(round_data: dict, last_review: str) -> str:
    """Собирает HTML-карточку вопроса для отправки в канал-копилку.

    Все тексты от LLM проходят через ``safe_html_with_code``: символы ``<`` и ``>``
    (SQL-условия, листинги) не должны ломать HTML-разметку карточки.
    """
    card = (
        f"{SAVE_CARD_TAG}\n"
        f"🐞 <b>Тема:</b> {safe_html_with_code(str(round_data.get('topic', '')))}\n\n"
        f"❓ <b>Вопрос:</b>\n{safe_html_with_code(str(round_data.get('question', '')))}\n\n"
        f"📖 <b>Эталонный разбор:</b>\n{safe_html_with_code(str(round_data.get('answer', '')))}"
    )
    if last_review:
        card += f"\n\n💡 <b>Разбор ответа ИИ:</b>\n{safe_html_with_code(last_review)}"
    return card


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


async def _ask_question(
    callback: types.CallbackQuery,
    state: FSMContext,
    section: KbSection | None = None,
) -> None:
    """Генерирует новый вопрос по выбранному или случайному разделу конспекта."""
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    history = load_history(data, HISTORY_KEY)
    asked = load_history(data, QUESTIONS_HISTORY_KEY)
    if section is None:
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
        lambda: generate_qa_question(section, exclude_questions=asked),
    )

    await state.update_data(
        {
            ROUND_KEY: asdict(question),
            ANSWER_SHOWN_KEY: False,
            REVIEW_KEY: "",
            HISTORY_KEY: append_history(history, section.title),
            QUESTIONS_HISTORY_KEY: append_history(asked, question.question),
        }
    )
    await state.set_state(QaStates.answering)

    in_topic = bool(data.get(PINNED_TOPIC_KEY))
    await callback.message.answer(
        f"🐞 <b>Вопрос по теме «{safe_html_with_code(question.topic)}»</b>\n\n"
        f"{safe_html_with_code(question.question)}\n\n"
        "Напиши свой ответ в чат сообщением:"
        f"{format_model_footer(question.model_name)}",
        reply_markup=qa_solving_kb(in_topic=in_topic),
        parse_mode="HTML",
    )


def _pinned_section(title: str | None) -> KbSection | None:
    """Находит раздел конспекта по названию закреплённой темы (если она задана)."""
    if not title:
        return None
    return next(
        (section for section in load_kb_sections() if section.title == title),
        None,
    )


async def _send_reference(
    message: types.Message,
    state: FSMContext,
    round_data: dict,
    user_id: int | None,
) -> None:
    """Показывает эталонный разбор и снимает режим ожидания ответа."""
    await state.set_state(None)
    await state.update_data({ANSWER_SHOWN_KEY: True})
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    await message.answer(
        f"📖 <b>Эталонный разбор</b>\n\n{safe_html_with_code(str(round_data.get('answer', '')))}",
        reply_markup=qa_finished_kb(
            can_save=_is_admin(user_id),
            in_topic=bool(pinned_topic),
        ),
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
        "«🎲 По всей базе» — случайная тема, «📚 Выбрать тему» — тренировка "
        "по выбранному разделу с продолжением «➡️ Ещё по теме».\n\n"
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
        "1. <b>Тема:</b>\n«🎲 По всей базе» — бот возьмёт случайный раздел "
        "конспекта,\n«📚 Выбрать тему» — тогда вопросы будут по выбранной теме.\n"
        "2. <b>Твой ответ:</b> пиши его в чат обычным сообщением, своими словами.\n"
        "3. <b>Оценка:</b> ИИ скажет, верный ответ, частично верный или неверный, "
        "похвалит за точные мысли и дополнит, чего не хватило до Senior QA.\n"
        "4. <b>Эталон (ответ):</b> в любой момент можно нажать\n«📖 Показать эталон», "
        "а потом взять\n«➡️ Ещё по теме», чтобы продолжить в той же теме, "
        "или\n«🎲 По всей базе» — для новой случайной темы.",
        reply_markup=qa_rule_kb(),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.START)
async def start_qa(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🎲 По всей базе»: сбрасывает закреплённую тему и берёт случайный раздел."""
    await callback.answer()
    await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_question(callback, state)


@qa_router.callback_query(F.data == QaCb.NEXT)
async def next_qa_question(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«➡️ Ещё по теме»: новый вопрос в закреплённой теме или по всей базе."""
    await callback.answer()
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    section = _pinned_section(pinned_topic)
    if section is None and pinned_topic:
        # Раздел пропал из конспекта — закрепление больше не действует.
        await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_question(callback, state, section=section)


def _topics_text(titles: list[str]) -> str:
    """Нумерованный список тем (HTML-экранирование названий сохранено)."""
    lines = [
        f"{index}. {html.escape(title)}" for index, title in enumerate(titles, start=1)
    ]
    return "📚 <b>Темы базы знаний</b>\n\n" + "\n".join(lines)


@qa_router.callback_query(F.data == QaCb.TOPICS)
async def choose_topic(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает кнопки-номера всех тем конспекта для ручного выбора."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    sections = load_kb_sections()
    if not sections:
        await state.set_state(None)
        await callback.message.answer(
            EMPTY_KB_MESSAGE,
            reply_markup=qa_menu_kb(),
            parse_mode="HTML",
        )
        return

    # Список фиксируем в FSM: по нему номер кнопки превращается в точную тему.
    titles = [section.title for section in sections]
    await state.update_data({TOPICS_KEY: titles})
    await callback.message.answer(
        _topics_text(titles),
        reply_markup=qa_topics_kb(len(sections)),
        parse_mode="HTML",
    )


@qa_router.callback_query(QaTopicCallback.filter())
async def start_topic_question(
    callback: types.CallbackQuery,
    callback_data: QaTopicCallback,
    state: FSMContext,
) -> None:
    """Запускает вопрос по теме, выбранной номером в списке."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    index = callback_data.index
    titles = load_history(await state.get_data(), TOPICS_KEY)
    sections = load_kb_sections()
    # Индекс мог устареть: сверяем с текущим списком конспекта и границами.
    chosen_section: KbSection | None = None
    if 0 <= index < min(len(titles), len(sections)):
        match = next(
            (section for section in sections if section.title == titles[index]),
            None,
        )
        chosen_section = match

    if chosen_section is None:
        await callback.message.answer(
            "Тема не найдена — открой список тем заново:",
            reply_markup=qa_menu_kb(),
        )
        return

    # Тема закрепляется: «➡️ Ещё по теме» продолжит именно её.
    await state.update_data({PINNED_TOPIC_KEY: chosen_section.title})
    await _ask_question(callback, state, section=chosen_section)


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

    user = callback.from_user
    await _send_reference(
        callback.message,
        state,
        round_data,
        user.id if user else None,
    )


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
    # Последний разбор ИИ держим в FSM — владелец может отправить его в копилку.
    await state.set_state(None)
    await state.update_data({REVIEW_KEY: verdict.reply})
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    user = message.from_user
    await message.answer(
        f"{verdict_label(verdict)}\n\n"
        f"{safe_html_with_code(verdict.reply)}"
        f"{format_model_footer(verdict.model_name)}",
        reply_markup=qa_finished_kb(
            can_save=_is_admin(user.id if user else None),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@qa_router.callback_query(F.data == QaCb.SAVE)
async def save_qa_card(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Отправляет вопрос и разбор в приватный канал-копилку (только владелец)."""
    if not callback.from_user or not _is_admin(callback.from_user.id):
        await callback.answer()
        return

    chat_id = _save_chat_id()
    if not chat_id:
        await callback.answer(NO_SAVE_CHAT_TEXT, show_alert=True)
        return

    data = await state.get_data()
    round_data: dict | None = data.get(ROUND_KEY)
    if not round_data:
        await callback.answer(
            "Вопрос уже устарел — запусти новый раунд", show_alert=True
        )
        return

    card = _save_card(round_data, str(data.get(REVIEW_KEY, "")))
    bot = callback.bot
    if bot is None:
        await callback.answer("Бот недоступен, попробуй ещё раз", show_alert=True)
        return

    try:
        await bot.send_message(
            chat_id=chat_id,
            text=card,
            parse_mode="HTML",
            disable_notification=True,
        )
    except TelegramBadRequest:
        await callback.answer("Не удалось отправить карточку в канал", show_alert=True)
        return

    # Клавиатура остаётся у игрока после отправки: помечаем кнопку как нажатую.
    message = callback.message
    if isinstance(message, types.Message):
        with contextlib.suppress(TelegramBadRequest):
            await message.edit_reply_markup(
                reply_markup=qa_finished_kb(
                    can_save=True,
                    saved=True,
                    in_topic=bool(data.get(PINNED_TOPIC_KEY)),
                )
            )
    await callback.answer("Сохранено в канал ✅")
