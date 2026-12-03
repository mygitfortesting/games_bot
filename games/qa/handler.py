"""Хендлеры игры «🐞 QA по базе знаний» — вопросы по конспекту для QA."""

import contextlib
import random
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import ItLevelCallback, MainCb
from games.common import (
    NO_SAVE_CHAT_TEXT,
    ItLevel,
    append_history,
    get_it_level,
    is_admin,
    load_history,
    numbered_topics_text,
    run_with_status,
    safe_html_with_code,
    save_card_body,
    save_chat_id,
    set_it_level,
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
    QaButton,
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
# Список названий тем в том же порядке, в каком они показаны кнопками-номерами.
TOPICS_KEY = "qa_topics_list"
# Закреплённая тема: пока она задана, «➡️ Ещё по теме» спрашивает тот же раздел.
PINNED_TOPIC_KEY = "qa_pinned_topic"
# История заданных вопросов: не даёт повторяться внутри закреплённой темы.
QUESTIONS_HISTORY_KEY = "qa_question_history"

# Тег первой строки карточки: по нему удобно искать вопросы копилки в канале.
# К тегу добавляется короткая метка уровня: «#qa_база · Middle».
SAVE_CARD_TAG = "#qa_база"


async def _current_level(state: FSMContext) -> ItLevel:
    """Уровень сложности из FSM (Middle, если игрок ещё не выбирал)."""
    return get_it_level(await state.get_data())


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


def _is_admin(user_id: int | None) -> bool:
    """Правда ли, что нажал владелец бота (сравнение с ``ADMIN_ID``)."""
    return is_admin(user_id)


def _save_chat_id() -> str:
    """ID канала для копилки: отдельный ``QA_SAVE_CHAT_ID`` или ``LOG_CHAT_ID``."""
    return save_chat_id()


def _save_card(round_data: dict, last_review: str, level: ItLevel) -> str:
    """Собирает HTML-карточку вопроса для отправки в канал-копилку.

    Все тексты от LLM проходят через ``safe_html_with_code``: символы ``<`` и ``>``
    (SQL-условия, листинги) не должны ломать HTML-разметку карточки. К тегу
    добавляется короткая метка уровня: ``#qa_база · Middle``.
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


class QaStates(StatesGroup):
    """Состояния FSM для игры «QA по базе знаний»."""

    answering = State()
    choosing_topic = State()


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
    message: types.Message,
    state: FSMContext,
    section: KbSection | None = None,
) -> None:
    """Генерирует новый вопрос по выбранному или случайному разделу конспекта."""
    data = await state.get_data()
    level = get_it_level(data)
    history = load_history(data, HISTORY_KEY)
    asked = load_history(data, QUESTIONS_HISTORY_KEY)
    if section is None:
        section = _pick_section(history)

    if section is None:
        await state.set_state(None)
        await message.answer(
            EMPTY_KB_MESSAGE,
            reply_markup=qa_menu_kb(level),
            parse_mode="HTML",
        )
        return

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
            HISTORY_KEY: append_history(history, section.title),
            QUESTIONS_HISTORY_KEY: append_history(asked, question.question),
        }
    )
    await state.set_state(QaStates.answering)

    in_topic = bool(data.get(PINNED_TOPIC_KEY))
    await message.answer(
        f"🐞 <b>Вопрос по теме «{safe_html_with_code(question.topic)}»</b>\n"
        f"🎯 <b>Уровень:</b> {level.label}\n\n"
        f"{safe_html_with_code(question.question)}\n\n"
        "<b>Напиши свой ответ в чат сообщением:</b>"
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
    answer = safe_html_with_code(str(round_data.get("answer", "")))
    model_name = str(round_data.get("model_name", ""))
    await message.answer(
        f"📖 <b>Эталонный разбор</b>\n\n{answer}{format_model_footer(model_name)}",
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

    # Старый раунд закрываем, историю тем и уровень сложности сохраняем.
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
    with contextlib.suppress(TelegramBadRequest):
        await callback.message.edit_text(
            _menu_text(level),
            reply_markup=qa_menu_kb(level),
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
        "похвалит за точные мысли и дополнит, чего не хватило до уровня, "
        "указанного в меню сложности (🟢 Junior / 🟡 Middle / 🔴 Senior).\n"
        "4. <b>Эталон:</b> после твоего ответа ИИ сравнивает его с эталоном и сразу "
        "показывает эталонный разбор, а до ответа его можно открыть досрочно "
        f"кнопкой «{QaButton.SHOW_ANSWER.text}». Потом возьми "
        "\n«➡️ Ещё по теме», чтобы продолжить в той же теме, "
        "или\n«🎲 По всей базе» — для новой случайной темы.",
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
    """«➡️ Ещё по теме»: новый вопрос в закреплённой теме или по всей базе."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    section = _pinned_section(pinned_topic)
    if section is None and pinned_topic:
        # Раздел пропал из конспекта — закрепление больше не действует.
        await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_question(callback.message, state, section=section)


def _topics_text(titles: list[str]) -> str:
    """Нумерованный список тем (HTML-экранирование названий сохранено)."""
    return numbered_topics_text(
        "📚 <b>Темы базы знаний</b>", titles, escape=safe_html_with_code
    )


@qa_router.callback_query(F.data == QaCb.TOPICS)
async def choose_topic(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает нумерованный список тем и ждёт номер темы в чате."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    sections = load_kb_sections()
    if not sections:
        await state.set_state(None)
        await callback.message.answer(
            EMPTY_KB_MESSAGE,
            reply_markup=qa_menu_kb(await _current_level(state)),
            parse_mode="HTML",
        )
        return

    # Список фиксируем в FSM: по нему введённый номер превращается в точную тему.
    titles = [section.title for section in sections]
    await state.update_data({TOPICS_KEY: titles})
    await state.set_state(QaStates.choosing_topic)
    await callback.message.answer(
        f"{_topics_text(titles)}\n\n"
        f"✍️ <b>Введи номер темы в чат (от 1 до {len(sections)}):</b>",
        reply_markup=qa_topics_kb(),
        parse_mode="HTML",
    )


@qa_router.message(QaStates.choosing_topic, F.text)
async def start_topic_question(message: types.Message, state: FSMContext) -> None:
    """Запускает вопрос по теме, номер которой игрок ввёл в чат."""
    titles = load_history(await state.get_data(), TOPICS_KEY)
    # Список мог устареть: сверяем номер с текущим списком конспекта и границами.
    sections = load_kb_sections()
    text = (message.text or "").strip()
    chosen_section: KbSection | None = None
    if text.isdigit() and 1 <= int(text) <= len(titles) <= len(sections):
        title = titles[int(text) - 1]
        chosen_section = next(
            (section for section in sections if section.title == title),
            None,
        )

    if chosen_section is None:
        await message.answer(
            f"<b>Введи номер темы числом от 1 до {len(titles)} или выбери кнопку ниже:</b>",
            reply_markup=qa_topics_kb(),
            parse_mode="HTML",
        )
        return

    # Тема закрепляется: «➡️ Ещё по теме» продолжит именно её.
    await state.update_data({PINNED_TOPIC_KEY: chosen_section.title})
    await _ask_question(message, state, section=chosen_section)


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
            reply_markup=qa_menu_kb(await _current_level(state)),
        )
        return

    level = await _current_level(state)
    status_message = await message.answer("🔍 Сверяю твой ответ с эталоном...")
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
    # Последний разбор ИИ держим в FSM — владелец может отправить его в копилку.
    await state.set_state(None)
    await state.update_data({REVIEW_KEY: verdict.reply, ANSWER_SHOWN_KEY: True})
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    user = message.from_user
    reference = safe_html_with_code(str(round_data.get("answer", "")))
    await message.answer(
        f"{verdict_label(verdict)}\n\n"
        f"{safe_html_with_code(verdict.reply)}\n\n"
        f"📖 <b>Эталонный разбор:</b>\n{reference}"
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

    card = _save_card(
        round_data,
        str(data.get(REVIEW_KEY, "")),
        get_it_level(data),
    )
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
