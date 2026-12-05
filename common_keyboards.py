"""Общие клавиатуры и кнопки главного меню."""

from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Protocol

from aiogram.filters.callback_data import CallbackData
from aiogram.types import BotCommand, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from games.common import ItLevel


class ButtonSpec(Protocol):
    """Любой Enum кнопки с полями text, cb и style."""

    @property
    def text(self) -> str: ...
    @property
    def cb(self) -> str: ...
    @property
    def style(self) -> str | None: ...


@dataclass(frozen=True)
class TextButtonSpec:
    """Кнопка, callback_data которой собирается фабрикой ``CallbackData``.

    Нужна там, где одной строки-сигнала мало (например номер варианта или тема
    викторины): ``Enum``-кнопки ``*Button`` описывают только простые сигналы.
    """

    text: str
    cb: str
    style: str | None = None


def text_button(text: str, cb: str, style: str | None = None) -> TextButtonSpec:
    """Короткая фабрика :class:`TextButtonSpec` для сборки клавиатур."""
    return TextButtonSpec(text=text, cb=cb, style=style)


# Единая подпись кнопки правил для ВСЕХ игр: локальные варианты
# («Правила игры», «📜 Правила игры») в games/*/keyboards.py запрещены.
RULES_BUTTON_TEXT = "🧭 Правила"
BACK_BUTTON_TEXT = "🔙 В начало"
# Подпись кнопки копилки после успешной отправки карточки.
SAVED_BUTTON_TEXT = "✅ Сохранено"


def rules_button(cb: str) -> TextButtonSpec:
    """Кнопка правил с общим текстом ``RULES_BUTTON_TEXT`` и сигналом игры."""
    return text_button(RULES_BUTTON_TEXT, cb)


def back_button(cb: str) -> TextButtonSpec:
    """Кнопка правил с общим текстом ``BACK_BUTTON_TEXT``."""
    return text_button(BACK_BUTTON_TEXT, cb)


def saved_button(cb: str) -> TextButtonSpec:
    """Кнопка «✅ Сохранено»: тот же сигнал копилки, но без повторной отправки.

    Живёт фабрикой, а не членом Enum: ``callback_data`` совпадает с
    «💾 В копилку», а такой дубль внутри одного ``*Button`` запрещён.
    """
    return text_button(SAVED_BUTTON_TEXT, cb)


# Метка выбранного уровня сложности в кнопках IT-тренажёров.
LEVEL_MARK = "✅ "


class ItLevelCallback(CallbackData, prefix="it_lvl"):
    """Переключение уровня сложности IT-тренажёров.

    ``scope`` говорит, откуда нажали: ``"menu"`` — общий раздел «💻 IT-игры»,
    ``"qa"`` / ``"sql"`` / ``"python"`` / ``"playwright"`` / ``"linux"`` /
    ``"git"`` — меню конкретного тренажёра.
    """

    level: ItLevel = ItLevel.MIDDLE
    scope: str = "menu"


# Все callback_data главного меню в одном месте.
class MainCb(StrEnum):
    MENU_MAIN = "menu:main"
    MENU_PROV_LAB = "menu:lab"
    MENU_LOGIC_LAB = "menu:logic"
    MENU_IT_GAMES = "menu:it"
    MENU_TRUTH = "menu:truth"
    MENU_RIDDLE = "menu:riddle"
    LAB_FORT = "lab:fort"
    LAB_ECHO = "lab:echo"
    LAB_COURAGE = "lab:courage"
    LAB_MANIPULATION = "lab:manipulation"
    LAB_DEVIL = "lab:devil"
    LAB_MOZG = "lab:mozg"
    IT_QA_KB = "it:qa-start"
    IT_SQL = "it:sql-open"
    IT_PYTHON = "it:python"
    IT_PLAYWRIGHT = "it:playwright"
    IT_LINUX = "it:linux"
    IT_GIT = "it:git"
    IT_AI_LLM = "it:ai-llm"


# Кнопки меню: значение — кортеж (текст, callback_data, стиль).
# Поля text/cb/style назначаются в __init__, чтобы до них было удобно дотянуться.
class MainButton(Enum):
    BACK_TO_MAIN = ("🏠 Главное меню", MainCb.MENU_MAIN, "primary")

    PROV_LAB = ("🧠 Провокативные игры", MainCb.MENU_PROV_LAB, None)
    LOGIC_LAB = ("🧩 Логические игры", MainCb.MENU_LOGIC_LAB, None)
    IT_GAMES = ("💻 IT-игры", MainCb.MENU_IT_GAMES, None)

    LAB_ECHO = ("🪞 Эхо-механизм", MainCb.LAB_ECHO, None)
    LAB_COURAGE = ("🥷 Тренажёр смелости", MainCb.LAB_COURAGE, None)
    LAB_MANIPULATION = (
        "🧊 Детектор манипуляций",
        MainCb.LAB_MANIPULATION,
        None,
    )
    LAB_DEVIL = ("🎭 Адвокат дьявола", MainCb.LAB_DEVIL, None)

    RIDDLE = ("🕵️ Детективная логика", MainCb.MENU_RIDDLE, None)
    LAB_FORT = ("🗝 Загадки Старца Фура", MainCb.LAB_FORT, None)
    LAB_MOZG = ("🧠 Мозгобойня", MainCb.LAB_MOZG, None)
    TRUTH_OR_FALSE = ("✅❌ Правда или ложь", MainCb.MENU_TRUTH, None)

    IT_QA = ("🐞 QA по базе знаний", MainCb.IT_QA_KB, None)
    IT_SQL = ("🗄 SQL-тренажёр", MainCb.IT_SQL, None)
    IT_PYTHON = ("🐍 Python-тренажёр", MainCb.IT_PYTHON, None)
    IT_PLAYWRIGHT = ("🎭 Playwright-тренажёр", MainCb.IT_PLAYWRIGHT, None)
    IT_LINUX = ("🐧 Linux-тренажёр", MainCb.IT_LINUX, None)
    IT_GIT = ("🌿 Git-тренажёр", MainCb.IT_GIT, None)
    IT_AI_LLM = ("🤖 AI &amp; LLM тренажёр", MainCb.IT_AI_LLM, None)

    # Общие кнопки возврата в свой раздел: их используют все игры вместо
    # локальных дублей в games/*/keyboards.py (сигнал ведёт на экран из MENU_SCREENS).
    BACK_TO_PROV = ("⬅️ К провокативным играм", MainCb.MENU_PROV_LAB, None)
    BACK_TO_LOGIC = ("⬅️ К логическим играм", MainCb.MENU_LOGIC_LAB, None)
    BACK_TO_IT = ("⬅️ К IT-играм", MainCb.MENU_IT_GAMES, None)

    def __init__(self, text: str, cb: str, style: str | None) -> None:
        self.text = text
        self.cb = cb
        self.style = style


@dataclass(frozen=True)
class BotCommandSpec:
    """Описание команды бота: команда без слэша, текст меню и подпись для логов."""

    command: str
    menu_text: str
    log_text: str

    @property
    def slash(self) -> str:
        """Команда в том виде, в каком её пишет пользователь: ``/start``."""
        return f"/{self.command}"

    def to_bot_command(self) -> BotCommand:
        """Превращает описание в ``BotCommand`` для меню Telegram."""
        return BotCommand(command=self.command, description=self.menu_text)


# Все команды бота в одном месте. Отсюда берут описание и ``set_main_menu``
# в ``bot.py``, и расшифровка команд в ленте событий ``services/analytics.py``.
BOT_COMMANDS: tuple[BotCommandSpec, ...] = (
    BotCommandSpec("start", "🏠 Главное меню", "🏠 команда /start"),
    BotCommandSpec("prov", "🧠 Провокативные игры", "🧠 команда /prov"),
    BotCommandSpec("logic", "🧩 Логические игры", "🧩 команда /logic"),
    BotCommandSpec("it", "💻 IT-игры", "💻 команда /it"),
    BotCommandSpec("help", "ℹ️ Справка по играм", "ℹ️ команда /help"),
)


def add_button(builder: InlineKeyboardBuilder, item: ButtonSpec) -> None:
    """Добавляет одну кнопку Enum-спекификации в билдер."""
    builder.button(text=item.text, callback_data=item.cb, style=item.style)


def add_it_level_row(
    builder: InlineKeyboardBuilder,
    current_level: ItLevel,
    scope: str,
) -> None:
    """Добавляет ряд из трёх кнопок переключения уровня сложности IT-тренажёров.

    Выбранный уровень помечается галочкой («✅ 🟡 Middle»), остальные — обычной
    подписью («🟢 Junior», «🔴 Senior»). ``scope`` уезжает в ``callback_data``,
    чтобы хендлер знал, какую клавиатуру перерисовывать.
    """
    for level in ItLevel:
        text = f"{LEVEL_MARK}{level.label}" if level is current_level else level.label
        builder.button(
            text=text,
            callback_data=ItLevelCallback(level=level, scope=scope).pack(),
        )


def build_menu(
    *buttons: ButtonSpec, sizes: tuple[int, ...] = (1,)
) -> InlineKeyboardMarkup:
    """Собирает готовую клавиатуру из кнопок; sizes задаёт раскладку по строкам."""
    builder = InlineKeyboardBuilder()
    for item in buttons:
        add_button(builder, item)
    builder.adjust(*sizes)
    return builder.as_markup()


# Сколько кнопок-номеров помещается в один ряд сетки номеров (по умолчанию).
NUMBER_BUTTONS_PER_ROW = 8


def number_rows(count: int, per_row: int = NUMBER_BUTTONS_PER_ROW) -> list[int]:
    """Раскладка сетки номеров 1..count: ряды по ``per_row`` и короткий последний."""
    full_rows, remainder = divmod(count, per_row)
    sizes = [per_row] * full_rows
    if remainder:
        sizes.append(remainder)
    return sizes


def add_number_buttons[CallbackT: CallbackData](
    builder: InlineKeyboardBuilder,
    count: int,
    callback_factory: type[CallbackT],
    per_row: int = NUMBER_BUTTONS_PER_ROW,
) -> None:
    """Добавляет кнопки-номера 1..count для любой игры.

    Имя единственного поля фабрики берётся из её модели: у ``EchoCallback`` это
    ``choice`` (номер варианта); поле фабрики берётся из её модели.
    Раскладку по ``per_row`` кнопок в ряд задаёт :func:`number_rows`.
    """
    fields = callback_factory.model_fields
    field_name = next(iter(fields)) if len(fields) == 1 else "choice"
    for index in range(count):
        builder.button(
            text=str(index + 1),
            callback_data=callback_factory(**{field_name: index}).pack(),
        )
    builder.adjust(*number_rows(count, per_row))


# ⬅️ Главное меню
# (заголовки разделов и сами экраны живут в bot.py: MENU_SCREENS).
def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура главного меню бота."""
    return build_menu(
        MainButton.PROV_LAB,
        MainButton.LOGIC_LAB,
        MainButton.IT_GAMES,
    )


def lab_menu_prov_keyboard() -> InlineKeyboardMarkup:
    """Меню «Провокативной лаборатории»: игры по русскому алфавиту, по две в ряд."""
    return build_menu(
        MainButton.LAB_DEVIL,
        MainButton.LAB_MANIPULATION,
        MainButton.LAB_COURAGE,
        MainButton.LAB_ECHO,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 2, 1),
    )


def lab_menu_logic_keyboard() -> InlineKeyboardMarkup:
    """Меню логических игр: кнопки идут по русскому алфавиту названий."""
    return build_menu(
        MainButton.RIDDLE,
        MainButton.LAB_FORT,
        MainButton.LAB_MOZG,
        MainButton.TRUTH_OR_FALSE,
        MainButton.BACK_TO_MAIN,
        sizes=(2, 2, 1),
    )


def it_menu_keyboard(current_level: ItLevel = ItLevel.MIDDLE) -> InlineKeyboardMarkup:
    """Меню раздела «💻 IT-игры»: тренажёры, ряд уровней и возврат.

    «🤖 AI & LLM тренажёр» стоит первым, шесть остальных тренажёров — сеткой
    2 × 3; ряд «🟢 Junior / 🟡 Middle / 🔴 Senior» переключает сложность сразу
    для всех IT-тренажёров.
    """
    builder = InlineKeyboardBuilder()
    add_it_level_row(builder, current_level, "menu")
    add_button(builder, MainButton.IT_AI_LLM)
    add_button(builder, MainButton.IT_QA)
    add_button(builder, MainButton.IT_SQL)
    add_button(builder, MainButton.IT_PYTHON)
    add_button(builder, MainButton.IT_PLAYWRIGHT)
    add_button(builder, MainButton.IT_LINUX)
    add_button(builder, MainButton.IT_GIT)
    add_button(builder, MainButton.BACK_TO_MAIN)
    builder.adjust(3, 1, 2, 2, 2, 1)
    return builder.as_markup()
