"""Хендлеры игры «🗄 SQL-тренажёр» — задачи по PostgreSQL с проверкой ответа."""

import contextlib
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
from games.sql.ai import (
    SQL_TOPICS,
    SqlTask,
    SqlVerdict,
    check_sql_answer,
    generate_sql_task,
    verdict_label,
)
from games.sql.keyboards import (
    SqlButton,
    SqlCb,
    SqlTopicCallback,
    sql_finished_kb,
    sql_menu_kb,
    sql_rule_kb,
    sql_solving_kb,
    sql_topics_kb,
)
from services.ai_client import format_model_footer

sql_router = Router(name="sql")

# Текст сообщения-заглушки, пока модель придумывает задачу.
PREPARING_TEXT = "⏳ Готовлю задачу по PostgreSQL..."

# Ключи FSM: текущий раунд, история задач, признак раскрытого эталона и последний разбор.
ROUND_KEY = "sql_round"
HISTORY_KEY = "sql_history"
ANSWER_SHOWN_KEY = "sql_answer_shown"
REVIEW_KEY = "sql_last_review"
# Список названий тем в том же порядке, в каком они показаны кнопками-номерами.
TOPICS_KEY = "sql_topics_list"
# Закреплённая тема: пока она задана, «➡️ Ещё по теме» спрашивает ту же тему.
PINNED_TOPIC_KEY = "sql_pinned_topic"
# История условий задач: не даёт повторяться задачам.
TASKS_HISTORY_KEY = "sql_task_history"

# Тег первой строки карточки: по нему удобно искать задачи копилки в канале.
# К тегу добавляется короткая метка уровня: «#sql_база · Senior».
SAVE_CARD_TAG = "#sql_база"


async def _current_level(state: FSMContext) -> ItLevel:
    """Уровень сложности из FSM (Middle, если игрок ещё не выбирал)."""
    return get_it_level(await state.get_data())


def _menu_text(level: ItLevel) -> str:
    """Стартовая карточка игры с выбранным уровнем сложности."""
    return (
        f"🗄 <b>SQL-тренажёр (PostgreSQL)</b>: {level.label}\n\n"
        "Практика SQL на диалекте PostgreSQL: схема таблиц и бизнес-условие, "
        "поиск бага в запросе или предсказание результата операции.\n\n"
        "«🎲 Случайная задача» — любая тема, «📚 Выбрать тему» — тренировка "
        "по выбранной теме с продолжением «➡️ Ещё по теме».\n\n"
        "Ответь своим SQL-запросом или объяснением — ИИ-ревьюер сравнит "
        "ответ с эталоном."
    )


def _is_admin(user_id: int | None) -> bool:
    """Правда ли, что нажал владелец бота (сравнение с ``ADMIN_ID``)."""
    return is_admin(user_id)


def _save_chat_id() -> str:
    """ID канала для копилки: отдельный ``QA_SAVE_CHAT_ID`` или ``LOG_CHAT_ID``."""
    return save_chat_id()


def _save_card(round_data: dict, last_review: str, level: ItLevel) -> str:
    """Собирает HTML-карточку задачи для отправки в канал-копилку.

    Все тексты от LLM проходят через ``safe_html_with_code``: символы ``<`` и ``>``
    в SQL (``age > 18``, ``id <> 0``) не должны ломать HTML-разметку карточки.
    К тегу добавляется короткая метка уровня: ``#sql_база · Senior``.
    """
    lines = (
        f"🗄 <b>Тема:</b> {safe_html_with_code(str(round_data.get('topic', '')))}",
        f"🎯 <b>Формат:</b> "
        f"{safe_html_with_code(str(round_data.get('task_type', '')))}",
        "",
        "❓ <b>Задача:</b>",
        safe_html_with_code(str(round_data.get("prompt_text", ""))),
        "",
        "📖 <b>Эталон:</b>",
        safe_html_with_code(str(round_data.get("answer", ""))),
    )
    return save_card_body(f"{SAVE_CARD_TAG} · {level.tag}", lines, last_review)


class SqlStates(StatesGroup):
    """Состояния FSM для игры «SQL-тренажёр»."""

    answering = State()


async def _ask_task(
    callback: types.CallbackQuery,
    state: FSMContext,
    topic: str | None = None,
) -> None:
    """Генерирует новую задачу по выбранной или случайной теме."""
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    level = get_it_level(data)
    history = load_history(data, HISTORY_KEY)
    asked = load_history(data, TASKS_HISTORY_KEY)

    status_message = await callback.message.answer(PREPARING_TEXT)
    task: SqlTask = await run_with_status(
        status_message,
        lambda: generate_sql_task(topic, exclude_tasks=asked, level=level),
    )

    await state.update_data(
        {
            ROUND_KEY: asdict(task),
            ANSWER_SHOWN_KEY: False,
            REVIEW_KEY: "",
            HISTORY_KEY: append_history(history, task.topic),
            TASKS_HISTORY_KEY: append_history(asked, task.prompt_text),
        }
    )
    await state.set_state(SqlStates.answering)

    in_topic = bool(data.get(PINNED_TOPIC_KEY))
    await callback.message.answer(
        f"🗄 <b>{safe_html_with_code(task.task_type)}</b>\n"
        f"<b>Тема:</b> «{safe_html_with_code(task.topic)}» · 🎯 {level.label}\n\n"
        f"{safe_html_with_code(task.prompt_text)}\n\n"
        "<b>Напиши свой ответ в чат сообщением:</b>"
        f"{format_model_footer(task.model_name)}",
        reply_markup=sql_solving_kb(in_topic=in_topic),
        parse_mode="HTML",
    )


async def _send_reference(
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
        f"📖 <b>Эталон</b>\n\n{answer}{format_model_footer(model_name)}",
        reply_markup=sql_finished_kb(
            can_save=_is_admin(user_id),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@sql_router.callback_query(F.data == MainCb.IT_SQL)
async def open_sql(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает стартовый экран игры «SQL-тренажёр»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Старый раунд закрываем, историю задач и уровень сложности сохраняем.
    await state.update_data({ROUND_KEY: None, ANSWER_SHOWN_KEY: False})
    await state.set_state(None)
    level = await _current_level(state)
    await callback.message.answer(
        _menu_text(level),
        reply_markup=sql_menu_kb(level),
        parse_mode="HTML",
    )


@sql_router.callback_query(ItLevelCallback.filter(F.scope == "sql"))
async def switch_sql_level(
    callback: types.CallbackQuery,
    callback_data: ItLevelCallback,
    state: FSMContext,
) -> None:
    """Переключает уровень сложности в меню SQL и перерисовывает стартовую карточку."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    level = callback_data.level
    await set_it_level(state, level)
    with contextlib.suppress(TelegramBadRequest):
        await callback.message.edit_text(
            _menu_text(level),
            reply_markup=sql_menu_kb(level),
            parse_mode="HTML",
        )


@sql_router.callback_query(F.data == SqlCb.RULES)
async def rule_sql(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «SQL-тренажёр»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.answer(
        "📜 <b>Правила игры «SQL-тренажёр»</b>\n\n"
        "1. <b>Тема:</b>\n«🎲 Случайная задача» — бот выберет любую тему,\n"
        "«📚 Выбрать тему» — задачи будут по выбранной теме.\n"
        "2. <b>Твой ответ:</b> пиши SQL-запрос или объяснение в чат сообщением.\n"
        "3. <b>Форматы задач:</b>\n"
        f"{SqlButton.START.text} — схема таблиц и бизнес-условие;\n"
        "🐞 поиск бага в запросе;\n"
        "🔮 предсказание результата операции.\n"
        "4. <b>Оценка:</b> ИИ примет любой эквивалентный PostgreSQL-запрос "
        "(CTE, подзапрос, JOIN) и укажет на краевые случаи по выбранному уровню "
        "сложности (🟢 Junior / 🟡 Middle / 🔴 Senior): NULL, дубликаты, "
        "ограничения, индексы.\n"
        "5. <b>Эталон:</b> после каждого твоего ответа ИИ сравнивает его с эталоном "
        "и сразу показывает эталонный SQL-запрос и разбор, а до ответа их можно "
        f"открыть досрочно кнопкой «{SqlButton.SHOW_ANSWER.text}». Потом возьми "
        "\n«➡️ Ещё по теме», чтобы продолжить в той же теме, "
        "или\n«🎲 Случайная задача» — для новой темы.",
        reply_markup=sql_rule_kb(),
        parse_mode="HTML",
    )


@sql_router.callback_query(F.data == SqlCb.START)
async def start_sql(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🎲 Случайная задача»: сбрасывает закреплённую тему и берёт любую."""
    await callback.answer()
    await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_task(callback, state)


@sql_router.callback_query(F.data == SqlCb.NEXT)
async def next_sql_task(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«➡️ Ещё по теме»: новая задача в закреплённой теме или любая."""
    await callback.answer()
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    if pinned_topic not in SQL_TOPICS:
        # Тема не найдена — закрепление больше не действует.
        await state.update_data({PINNED_TOPIC_KEY: None})
        pinned_topic = None
    await _ask_task(callback, state, topic=pinned_topic)


def _topics_text(titles: list[str]) -> str:
    """Нумерованный список тем (HTML-экранирование названий сохранено)."""
    return numbered_topics_text(
        "📚 <b>Темы тренажёра</b>", titles, escape=safe_html_with_code
    )


@sql_router.callback_query(F.data == SqlCb.TOPICS)
async def choose_topic(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает кнопки-номера всех тем тренажёра для ручного выбора."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Список фиксируем в FSM: по нему номер кнопки превращается в точную тему.
    titles = list(SQL_TOPICS)
    await state.update_data({TOPICS_KEY: titles})
    await callback.message.answer(
        _topics_text(titles),
        reply_markup=sql_topics_kb(len(titles)),
        parse_mode="HTML",
    )


@sql_router.callback_query(SqlTopicCallback.filter())
async def start_topic_task(
    callback: types.CallbackQuery,
    callback_data: SqlTopicCallback,
    state: FSMContext,
) -> None:
    """Запускает задачу по теме, выбранной номером в списке."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    index = callback_data.index
    titles = load_history(await state.get_data(), TOPICS_KEY)
    # Индекс мог устареть: сверяем сохранённый список с текущими темами и границами.
    chosen_topic: str | None = None
    if 0 <= index < min(len(titles), len(SQL_TOPICS)) and titles[index] in SQL_TOPICS:
        chosen_topic = titles[index]

    if chosen_topic is None:
        await callback.message.answer(
            "Тема не найдена — открой список тем заново:",
            reply_markup=sql_menu_kb(await _current_level(state)),
        )
        return

    # Тема закрепляется: «➡️ Ещё по теме» продолжит именно её.
    await state.update_data({PINNED_TOPIC_KEY: chosen_topic})
    await _ask_task(callback, state, topic=chosen_topic)


@sql_router.callback_query(F.data == SqlCb.SHOW_ANSWER)
async def show_reference(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает эталон текущей задачи."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await callback.message.answer(
            "Задача не найдена. Запусти новую:",
            reply_markup=sql_finished_kb(),
        )
        return

    user = callback.from_user
    await _send_reference(
        callback.message,
        state,
        round_data,
        user.id if user else None,
    )


@sql_router.message(SqlStates.answering, F.text)
async def process_sql_answer(message: types.Message, state: FSMContext) -> None:
    """Оценивает текстовый ответ игрока по эталону."""
    if not message.text:
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Задача устарела или не найдена. Запусти новую:",
            reply_markup=sql_menu_kb(await _current_level(state)),
        )
        return

    level = await _current_level(state)
    status_message = await message.answer("🔍 Проверяю твой SQL...")
    verdict: SqlVerdict = await run_with_status(
        status_message,
        lambda: check_sql_answer(
            task_text=str(round_data.get("prompt_text", "")),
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
        f"📖 <b>Эталон</b>\n\n{reference}"
        f"{format_model_footer(verdict.model_name)}",
        reply_markup=sql_finished_kb(
            can_save=_is_admin(user.id if user else None),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@sql_router.callback_query(F.data == SqlCb.SAVE)
async def save_sql_card(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Отправляет задачу и разбор в приватный канал-копилку (только владелец)."""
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
        await callback.answer("Задача уже устарела — запусти новую", show_alert=True)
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
                reply_markup=sql_finished_kb(
                    can_save=True,
                    saved=True,
                    in_topic=bool(data.get(PINNED_TOPIC_KEY)),
                )
            )
    await callback.answer("Сохранено в канал ✅")
