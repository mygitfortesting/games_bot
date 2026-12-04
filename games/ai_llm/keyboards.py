"""Клавиатуры и сигналы для игры «🤖 AI & LLM тренажёр»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from common_keyboards import (
    BACK_BUTTON_TEXT,
    RULES_BUTTON_TEXT,
    ButtonSpec,
    MainButton,
    MainCb,
    TextButtonSpec,
    add_button,
    add_it_level_row,
    build_menu,
    text_button,
)
from games.common import ItLevel

# Место переключения уровня в callback_data: ряд уровней меню этой игры.
LEVEL_SCOPE = "ai_llm"


class AiLlmCb(StrEnum):
    """Сигналы callback_data игры «AI & LLM тренажёр».

    Внутренние сигналы никогда не совпадают с ``MainCb.IT_AI_LLM``
    (``it:ai-llm``): это отдельный сигнал открытия экрана игры из меню,
    иначе фильтр экрана перехватил бы старт раунда.
    """

    START = "it:ai-round"
    RULES = "it:ai-rules"
    NEXT = "it:ai-next"
    SHOW_ANSWER = "it:ai-show-answer"
    SAVE = "it:ai-save"
    TOPICS = "it:ai-topics"


class AiLlmTopicCallback(CallbackData, prefix="ai_llm_topic"):
    """Выбор конкретной темы тренажёра по её номеру в списке."""

    index: int


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: `callback_data` совпадает с «💾 В копилку»,
    а такой дубль внутри одного `*Button` запрещён.
    """
    return text_button("✅ Сохранено", cb)


class AiLlmButton(Enum):
    """Кнопки игры: кортеж (текст, callback_data, стиль)."""

    START = ("🎲 Случайный вопрос", AiLlmCb.START, None)
    TOPICS = ("📚 Выбрать тему", AiLlmCb.TOPICS, None)
    RULES = (RULES_BUTTON_TEXT, AiLlmCb.RULES, None)
    SHOW_ANSWER = ("📖 Показать эталон", AiLlmCb.SHOW_ANSWER, "primary")
    SAVE = ("💾 В копилку", AiLlmCb.SAVE, "success")
    # Следующая задача внутри закреплённой темы.
    NEXT_IN_TOPIC = ("➡️ Ещё по теме", AiLlmCb.NEXT, None)
    # Возврат на стартовый экран самой игры (открывается MainCb.IT_AI_LLM).
    # В cb кладём именно строковый сигнал, а не Enum MainButton: иначе в
    # callback_data уйдёт кортеж и кнопка сломается.
    BACK = (BACK_BUTTON_TEXT, MainCb.IT_AI_LLM, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


def ai_llm_menu_kb(
    current_level: ItLevel = ItLevel.MIDDLE,
) -> InlineKeyboardMarkup:
    """Стартовое меню игры: вопрос, выбор темы, уровень, возврат и правила.

    Это меню игры, поэтому возврат ведёт в раздел «💻 IT-игры»
    (``MainButton.BACK_TO_IT``), а не в саму игру. Ряд уровней меняет сложность
    задач и ревью (``scope="ai_llm"``).
    """
    builder = InlineKeyboardBuilder()
    add_it_level_row(builder, current_level, LEVEL_SCOPE)
    add_button(builder, AiLlmButton.START)
    add_button(builder, AiLlmButton.TOPICS)
    add_button(builder, MainButton.BACK_TO_IT)
    add_button(builder, AiLlmButton.RULES)
    builder.adjust(3, 2, 2)
    return builder.as_markup()


def ai_llm_topics_kb() -> InlineKeyboardMarkup:
    """Клавиатура выбора темы: запуск задачи и возврат в меню игры.

    Темы выбираются вводом номера в чат, поэтому кнопок-номеров здесь нет:
    клавиатура остаётся компактной при любой длине списка тем.
    """
    return build_menu(
        AiLlmButton.BACK,
        AiLlmButton.START,
        sizes=(2,),
    )


def ai_llm_rule_kb() -> InlineKeyboardMarkup:
    """Клавиатура на экране правил: задача, темы и возврат в меню игры."""
    return build_menu(
        AiLlmButton.START,
        AiLlmButton.TOPICS,
        AiLlmButton.BACK,
        sizes=(2, 1),
    )


def ai_llm_solving_kb(in_topic: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура во время ответа: эталон, следующая кнопка и возврат.

    Возврат в меню игры («🔙 В начало») всегда замыкает клавиатуру отдельным
    нижним рядом: раунд закрывается кнопкой, а не уходом из игры.
    """
    buttons: list[ButtonSpec] = [
        AiLlmButton.SHOW_ANSWER,
        AiLlmButton.START,
        AiLlmButton.BACK,
    ]
    if in_topic:
        buttons.append(AiLlmButton.NEXT_IN_TOPIC)
    return build_menu(*buttons, sizes=(2, 2))


def ai_llm_finished_kb(
    can_save: bool = False,
    saved: bool = False,
    in_topic: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура после раскрытия эталона: следующая задача, темы и возврат.

    Для владельца бота (``can_save=True``) добавляется кнопка отправки задачи
    в приватный канал: «💾 В копилку» или «✅ Сохранено», если уже отправили.
    ``in_topic=True`` добавляет ряд «➡️ Ещё по теме» по закреплённой теме.
    """
    builder = InlineKeyboardBuilder()
    if can_save:
        add_button(
            builder,
            saved_button(AiLlmCb.SAVE) if saved else AiLlmButton.SAVE,
        )
    if in_topic:
        add_button(builder, AiLlmButton.NEXT_IN_TOPIC)
    add_button(builder, AiLlmButton.START)
    add_button(builder, AiLlmButton.TOPICS)
    add_button(builder, AiLlmButton.BACK)
    # «🎲 Случайный вопрос» и «📚 Выбрать тему» стоят в одном ряду.
    rows: list[int] = []
    if can_save:
        rows.append(1)
    if in_topic:
        rows.append(1)
    rows.extend((2, 1))
    builder.adjust(*rows)
    return builder.as_markup()


__all__ = [
    "LEVEL_SCOPE",
    "AiLlmButton",
    "AiLlmCb",
    "AiLlmTopicCallback",
    "ai_llm_finished_kb",
    "ai_llm_menu_kb",
    "ai_llm_rule_kb",
    "ai_llm_solving_kb",
    "ai_llm_topics_kb",
    "saved_button",
]
