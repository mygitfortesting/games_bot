"""Хендлеры игры «🤖 AI & LLM тренажёр» — разработка и тестирование AI-фич."""

import contextlib
import logging
from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from common_keyboards import ItLevelCallback, MainCb
from games.ai_llm.ai import (
    AI_LLM_TOPICS,
    AiLlmTask,
    AiLlmVerdict,
    check_ai_llm_answer,
    generate_ai_llm_task,
    verdict_label,
)
from games.ai_llm.keyboards import (
    LEVEL_SCOPE,
    AiLlmButton,
    AiLlmCb,
    ai_llm_finished_kb,
    ai_llm_menu_kb,
    ai_llm_rule_kb,
    ai_llm_solving_kb,
    ai_llm_topics_kb,
)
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
from services.ai_client import format_model_footer

logger = logging.getLogger(__name__)

ai_llm_router = Router(name="ai_llm")

# Текст сообщения-заглушки, пока модель придумывает задачу.
PREPARING_TEXT = "⏳ Готовлю задачу по AI & LLM..."

# Ключи FSM: текущий раунд, история тем, признак раскрытого эталона и разбор.
ROUND_KEY = "ai_llm_round"
HISTORY_KEY = "ai_llm_history"
ANSWER_SHOWN_KEY = "ai_llm_answer_shown"
REVIEW_KEY = "ai_llm_last_review"
# Список названий тем в том же порядке, в каком он показан в нумерованном списке.
TOPICS_KEY = "ai_llm_topics_list"
# Закреплённая тема: пока она задана, «➡️ Ещё по теме» спрашивает ту же тему.
PINNED_TOPIC_KEY = "ai_llm_pinned_topic"
# История условий задач: не даёт повторяться задачам.
TASKS_HISTORY_KEY = "ai_llm_task_history"

# Тег первой строки карточки: по нему удобно искать задачи копилки в канале.
# К тегу добавляется короткая метка уровня: «#ai_llm_база · Senior».
SAVE_CARD_TAG = "#ai_llm_база"


class AiLlmStates(StatesGroup):
    """Состояния FSM для игры «AI & LLM тренажёр»."""

    answering = State()
    choosing_topic = State()


async def _current_level(state: FSMContext) -> ItLevel:
    """Уровень сложности из FSM (Middle, если игрок ещё не выбирал)."""
    return get_it_level(await state.get_data())


def _menu_text(level: ItLevel) -> str:
    """Стартовая карточка игры с выбранным уровнем сложности."""
    return (
        f"🤖 <b>AI &amp; LLM тренажёр</b>\n"
        f"🎯 <b>Уровень сложности:</b> {level.label}\n\n"
        "Практика разработки и тестирования AI-приложений: вопросы с "
        "собеседования, поиск проблем в промптах и проектирование проверок "
        "AI-фич.\n\n"
        "«🎲 Случайный вопрос» — любая тема,\n"
        "«📚 Выбрать тему» — тренировка по выбранной теме с продолжением,\n"
        "«➡️ Ещё по теме».\n\n"
        "Ответь текстом — ИИ-ревьюер сравнит ответ с эталоном и сразу покажет "
        "разбор."
    )


def _save_card(round_data: dict, last_review: str, level: ItLevel) -> str:
    """Собирает HTML-карточку задачи для отправки в канал-копилку.

    Все тексты от LLM проходят через ``safe_html_with_code``: символы ``<`` и
    ``>`` в промптах (``a < b``, ``id <> 0``) не должны ломать HTML-разметку
    карточки. К тегу добавляется короткая метка уровня: ``#ai_llm_база · Senior``.
    """
    lines = (
        f"🤖 <b>Тема:</b> {safe_html_with_code(str(round_data.get('topic', '')))}",
        "🎯 <b>Формат:</b> "
        f"{safe_html_with_code(str(round_data.get('task_type', '')))}",
        "",
        "❓ <b>Задача:</b>",
        safe_html_with_code(str(round_data.get("prompt_text", ""))),
        "",
        "📖 <b>Эталон:</b>",
        safe_html_with_code(str(round_data.get("answer", ""))),
    )
    return save_card_body(f"{SAVE_CARD_TAG} · {level.tag}", lines, last_review)


def _topics_text(titles: list[str]) -> str:
    """Нумерованный список тем (HTML-экранирование названий сохранено)."""
    return numbered_topics_text(
        "📚 <b>Темы тренажёра</b>", titles, escape=safe_html_with_code
    )


async def _ask_task(
    message: types.Message,
    state: FSMContext,
    topic: str | None = None,
) -> None:
    """Генерирует новую задачу по выбранной или случайной теме."""
    data = await state.get_data()
    level = get_it_level(data)
    history = load_history(data, HISTORY_KEY)
    asked = load_history(data, TASKS_HISTORY_KEY)

    status_message = await message.answer(PREPARING_TEXT)
    task: AiLlmTask = await run_with_status(
        status_message,
        lambda: generate_ai_llm_task(topic, exclude_tasks=asked, level=level),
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
    await state.set_state(AiLlmStates.answering)

    in_topic = bool(data.get(PINNED_TOPIC_KEY))
    await message.answer(
        f"🤖 <b>{safe_html_with_code(task.task_type)}</b>:\n{level.label}\n\n"
        f"<b>Тема:</b> «{safe_html_with_code(task.topic)}»\n\n"
        f"{safe_html_with_code(task.prompt_text)}\n\n"
        "<b>Напиши свой ответ в чат сообщением:</b>"
        f"{format_model_footer(task.model_name)}",
        reply_markup=ai_llm_solving_kb(in_topic=in_topic),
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
        reply_markup=ai_llm_finished_kb(
            can_save=is_admin(user_id),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@ai_llm_router.callback_query(F.data == MainCb.IT_AI_LLM)
async def open_ai_llm(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Открывает стартовый экран игры «AI & LLM тренажёр»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Старый раунд закрываем, историю задач и уровень сложности сохраняем.
    await state.update_data({ROUND_KEY: None, ANSWER_SHOWN_KEY: False})
    await state.set_state(None)
    level = await _current_level(state)
    await callback.message.answer(
        _menu_text(level),
        reply_markup=ai_llm_menu_kb(level),
        parse_mode="HTML",
    )


@ai_llm_router.callback_query(ItLevelCallback.filter(F.scope == LEVEL_SCOPE))
async def switch_ai_llm_level(
    callback: types.CallbackQuery,
    callback_data: ItLevelCallback,
    state: FSMContext,
) -> None:
    """Переключает уровень в меню игры и перерисовывает стартовую карточку."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    level = callback_data.level
    await set_it_level(state, level)
    with contextlib.suppress(TelegramBadRequest):
        await callback.message.edit_text(
            _menu_text(level),
            reply_markup=ai_llm_menu_kb(level),
            parse_mode="HTML",
        )


@ai_llm_router.callback_query(F.data == AiLlmCb.RULES)
async def rule_ai_llm(callback: types.CallbackQuery) -> None:
    """Показывает правила игры «AI & LLM тренажёр»."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    await callback.message.answer(
        "📜 <b>Правила игры «AI &amp; LLM тренажёр»</b>\n\n"
        "1. <b>Тема:</b>\n«🎲 Случайный вопрос» — бот выберет любую тему,\n"
        "«📚 Выбрать тему» — задачи будут по выбранной теме.\n"
        "2. <b>Твой ответ:</b> пиши объяснение, промпт или план проверки в чат "
        "сообщением.\n"
        "3. <b>Форматы задач:</b>\n"
        "❓ вопрос с собеседования;\n"
        "🐞 поиск проблемы в AI-кейсе или промпте;\n"
        "🛠 проектирование проверки AI-фичи.\n"
        "4. <b>Оценка:</b> ИИ примет любой эквивалентный по смыслу вариант "
        "и укажет на краевые случаи по выбранному уровню сложности:\n"
        "(🟢 Junior / 🟡 Middle / 🔴 Senior): недетерминизм, галлюцинации, "
        "валидация формата, безопасность, стоимость.\n"
        "5. <b>Эталон:</b> после каждого твоего ответа ИИ сравнивает его с эталоном "
        "и сразу показывает эталонный разбор, а до ответа его можно "
        f"открыть досрочно кнопкой «{AiLlmButton.SHOW_ANSWER.text}». Потом "
        "возьми\n«➡️ Ещё по теме», чтобы продолжить в той же теме, "
        "или\n«🎲 Случайный вопрос» — для новой темы.",
        reply_markup=ai_llm_rule_kb(),
        parse_mode="HTML",
    )


@ai_llm_router.callback_query(F.data == AiLlmCb.START)
async def start_ai_llm(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«🎲 Случайный вопрос»: сбрасывает закреплённую тему и берёт любую."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return
    await state.update_data({PINNED_TOPIC_KEY: None})
    await _ask_task(callback.message, state)


@ai_llm_router.callback_query(F.data == AiLlmCb.NEXT)
async def next_ai_llm_task(callback: types.CallbackQuery, state: FSMContext) -> None:
    """«➡️ Ещё по теме»: новая задача в закреплённой теме или любая."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return
    pinned_topic = (await state.get_data()).get(PINNED_TOPIC_KEY)
    if pinned_topic not in AI_LLM_TOPICS:
        # Тема не найдена — закрепление больше не действует.
        await state.update_data({PINNED_TOPIC_KEY: None})
        pinned_topic = None
    await _ask_task(callback.message, state, topic=pinned_topic)


@ai_llm_router.callback_query(F.data == AiLlmCb.TOPICS)
async def choose_topic(callback: types.CallbackQuery, state: FSMContext) -> None:
    """Показывает нумерованный список тем и ждёт номер темы в чате."""
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    # Список фиксируем в FSM: по нему введённый номер превращается в точную тему.
    titles = list(AI_LLM_TOPICS)
    await state.update_data({TOPICS_KEY: titles})
    await state.set_state(AiLlmStates.choosing_topic)
    await callback.message.answer(
        f"{_topics_text(titles)}\n\n"
        f"✍️ <b>Введи номер темы в чат (от 1 до {len(titles)}):</b>",
        reply_markup=ai_llm_topics_kb(),
        parse_mode="HTML",
    )


@ai_llm_router.message(AiLlmStates.choosing_topic, F.text)
async def start_topic_task(message: types.Message, state: FSMContext) -> None:
    """Запускает задачу по теме, номер которой игрок ввёл в чат."""
    titles = load_history(await state.get_data(), TOPICS_KEY)
    # Список мог устареть: сверяем номер с текущими темами и границами.
    text = (message.text or "").strip()
    chosen_topic: str | None = None
    if text.isdigit() and 1 <= int(text) <= len(titles) <= len(AI_LLM_TOPICS):
        title = titles[int(text) - 1]
        if title in AI_LLM_TOPICS:
            chosen_topic = title

    if chosen_topic is None:
        await message.answer(
            f"<b>Введи номер темы числом от 1 до {len(titles)} "
            "или выбери кнопку ниже:</b>",
            reply_markup=ai_llm_topics_kb(),
            parse_mode="HTML",
        )
        return

    # Тема закрепляется: «➡️ Ещё по теме» продолжит именно её.
    await state.update_data({PINNED_TOPIC_KEY: chosen_topic})
    await _ask_task(message, state, topic=chosen_topic)


@ai_llm_router.callback_query(F.data == AiLlmCb.SHOW_ANSWER)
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
            reply_markup=ai_llm_finished_kb(),
        )
        return

    user = callback.from_user
    await _send_reference(
        callback.message,
        state,
        round_data,
        user.id if user else None,
    )


@ai_llm_router.message(AiLlmStates.answering, F.text)
async def process_ai_llm_answer(
    message: types.Message,
    state: FSMContext,
) -> None:
    """Оценивает текстовый ответ игрока и всегда показывает эталон."""
    if not message.text:
        return

    round_data: dict | None = (await state.get_data()).get(ROUND_KEY)
    if not round_data:
        await state.set_state(None)
        await message.answer(
            "Задача устарела или не найдена. Запусти новую:",
            reply_markup=ai_llm_menu_kb(await _current_level(state)),
        )
        return

    level = await _current_level(state)
    status_message = await message.answer("🔍 Проверяю твой ответ...")
    verdict: AiLlmVerdict = await run_with_status(
        status_message,
        lambda: check_ai_llm_answer(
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
        reply_markup=ai_llm_finished_kb(
            can_save=is_admin(user.id if user else None),
            in_topic=bool(pinned_topic),
        ),
        parse_mode="HTML",
    )


@ai_llm_router.callback_query(F.data == AiLlmCb.SAVE)
async def save_ai_llm_card(
    callback: types.CallbackQuery,
    state: FSMContext,
) -> None:
    """Отправляет задачу и разбор в приватный канал-копилку (только владелец)."""
    user = callback.from_user
    if user is None or not is_admin(user.id):
        await callback.answer()
        return

    chat_id = save_chat_id()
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
        logger.warning("Failed to send AI & LLM card to save chat %s", chat_id)
        await callback.answer("Не удалось отправить карточку в канал", show_alert=True)
        return

    # Клавиатура остаётся у игрока после отправки: помечаем кнопку как нажатую.
    message = callback.message
    if isinstance(message, types.Message):
        with contextlib.suppress(TelegramBadRequest):
            await message.edit_reply_markup(
                reply_markup=ai_llm_finished_kb(
                    can_save=True,
                    saved=True,
                    in_topic=bool(data.get(PINNED_TOPIC_KEY)),
                )
            )
    await callback.answer("Сохранено в канал ✅")


__all__ = [
    "ANSWER_SHOWN_KEY",
    "HISTORY_KEY",
    "PINNED_TOPIC_KEY",
    "PREPARING_TEXT",
    "REVIEW_KEY",
    "ROUND_KEY",
    "SAVE_CARD_TAG",
    "TASKS_HISTORY_KEY",
    "TOPICS_KEY",
    "AiLlmStates",
    "ai_llm_router",
    "process_ai_llm_answer",
    "save_ai_llm_card",
]
