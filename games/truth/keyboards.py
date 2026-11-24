"""Клавиатуры и сигналы для игры «✅❌ Правда или ложь»."""

from enum import Enum, StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup

from common_keyboards import MainButton, build_menu

TRUTH_TOPICS: dict[str, str] = {
    # 9 смысловых пар: каждая пара занимает один ряд из двух кнопок.
    "cinema": "🎬 Кино",
    "music": "🎵 Музыка",
    "by_lit": "🌾 Белорусская литература",
    "ru_lit": "📖 Русская литература",
    "by_history": "🏰 История Беларуси",
    "world_history": "🏛 Всемирная история",
    "tech": "💻 IT и технологии",
    "future_tech": "🔮 Технологии будущего",
    "space": "🚀 Космос",
    "science": "🌍 Наука и мир",
    "health": "🩺 Здоровье и тело",
    "food": "🍽 Еда и гастрономия",
    "biohacking": "🧬 Мозг и биохакинг",
    "psychology": "🧠 Психология",
    "body_language": "🎭 Язык тела и ложь",
    "sex_relations": "💋 Секс и отношения",
    "survival": "🏕 Выживание в дикой природе",
    "geek_games": "🎮 Игры и гик-культура",
}


class TruthCb(StrEnum):
    """Все сигналы callback_data игры «Правда или ложь»."""

    CHOOSE_TOPIC = "truth:choose-topic"
    NEXT = "truth:next"


class TruthTopicCallback(CallbackData, prefix="truth_topic"):
    """Фабрика callback_data для выбора темы игры."""

    topic: str


class TruthAnswerCallback(CallbackData, prefix="truth_ans"):
    """Фабрика callback_data для ответа: Правда (True) или Ложь (False)."""

    choice: bool


class TruthButton(Enum):
    """Кнопки игры: (текст, сигнал, стиль).

    У кнопок ответа ``TRUE``/``FALSE`` вместо сигнала ``None``: ``callback_data``
    им упаковывает ``TruthAnswerCallback``, поэтому поле ``cb`` заполняется уже
    после разбора ``choice`` (см. ``__init__``).
    """

    NEXT = ("➡️ Дальше", TruthCb.NEXT, "success")
    CHANGE_TOPIC = ("🔄 Сменить тему", TruthCb.CHOOSE_TOPIC, None)
    TRUE = ("✅ Правда", None, "success")
    FALSE = ("❌ Ложь", None, "danger")

    def __init__(self, text: str, cb: str | None, style: str | None) -> None:
        self.text = text
        self.style = style
        # True — кнопка «Правда», False — «Ложь», None — навигационная кнопка.
        self.answer: bool | None = self._answer_choice()
        self.cb: str = (
            TruthAnswerCallback(choice=self.answer).pack()
            if self.answer is not None
            else str(cb)
        )

    def _answer_choice(self) -> bool | None:
        """Возвращает выбранный ответ или ``None``, если кнопка не ответная."""
        match self.name:
            case "TRUE":
                return True
            case "FALSE":
                return False
        return None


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
    """Клавиатура выбора одной из 18 тем викторины (9 рядов по 2 кнопки)."""
    topic_buttons = [
        TopicButton(text, topic_id) for topic_id, text in TRUTH_TOPICS.items()
    ]
    return build_menu(
        *topic_buttons,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 2, 2, 2, 2, 2, 2, 2, 2, 1),
    )


def truth_game_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура раунда: кнопки выбора ответа и служебные кнопки."""
    return build_menu(
        TruthButton.TRUE,
        TruthButton.FALSE,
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
