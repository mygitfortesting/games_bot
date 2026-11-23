"""Клавиатуры и сигналы для игры «✅❌ Правда или ложь»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainButton, build_menu

TRUTH_TOPICS: dict[str, str] = {
    "cinema": "🎬 Кино",
    "music": "🎵 Музыка",
    "ru_lit": "📖 Русская литература",
    "by_lit": "🌾 Белорусская литература",
    "by_history": "🏰 История Беларуси",
    "world_history": "🏛 Всемирная история",
    "tech": "💻 IT и технологии",
    "future_tech": "🔮 Технологии будущего",
    "space": "🚀 Космос",
    "science": "🌍 Наука и мир",
    "health": "🩺 Здоровье и тело",
    "biohacking": "🧬 Мозг и биохакинг",
    "psychology": "🧠 Психология",
    "geek_games": "🎮 Игры и гик-культура",
    "food": "🍽 Еда и гастрономия",
    "random": "🎲 Случайная тема",
}


class TruthCb(StrEnum):
    """Все сигналы callback_data игры «Правда или ложь»."""

    CHOOSE_TOPIC = "truth:choose-topic"
    NEXT = "truth:next"


class TruthButton(Enum):
    """Кнопки навигации игры: (текст, сигнал, стиль)."""

    NEXT = ("➡️ Дальше", TruthCb.NEXT, "success")
    CHANGE_TOPIC = ("🔄 Сменить тему", TruthCb.CHOOSE_TOPIC, "primary")

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


class TruthTopicCallback(CallbackData, prefix="truth_topic"):
    """Фабрика callback_data для выбора темы игры."""

    topic: str


class TruthAnswerCallback(CallbackData, prefix="truth_ans"):
    """Фабрика callback_data для ответа: Правда (True) или Ложь (False)."""

    choice: bool


class TopicButton:
    """Спецификация кнопки выбора темы, совместимая с ButtonSpec."""

    def __init__(self, text: str, topic_id: str, style: str | None = None) -> None:
        self.text = text
        self.cb = TruthTopicCallback(topic=topic_id).pack()
        self.style = style


class TruthAnswerButton:
    """Спецификация кнопки ответа «Правда» или «Ложь», совместимая с ButtonSpec."""

    def __init__(self, text: str, choice: bool, style: str | None = None) -> None:
        self.text = text
        self.cb = TruthAnswerCallback(choice=choice).pack()
        self.style = style


def truth_topics_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора одной из 16 тем викторины."""
    topic_buttons = [
        TopicButton(text, topic_id) for topic_id, text in TRUTH_TOPICS.items()
    ]
    return build_menu(
        *topic_buttons,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 2, 2, 2, 2, 2, 2, 2, 1),
    )


def truth_game_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура раунда: кнопки выбора ответа и служебные кнопки."""
    return build_menu(
        TruthAnswerButton("✅ Правда", choice=True, style="success"),
        TruthAnswerButton("❌ Ложь", choice=False, style="danger"),
        TruthButton.CHANGE_TOPIC,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 2),
    )


def truth_after_answer_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура после ответа: следующий вопрос, смена темы или главное меню."""
    return build_menu(
        TruthButton.NEXT,
        TruthButton.CHANGE_TOPIC,
        MainButton.BACK_TO_MAIN,
        sizes=(1, 2),
    )
