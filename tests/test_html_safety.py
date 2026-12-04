"""Регресс: текст LLM с `<` / `>` не ломает HTML во всех играх.

Раньше такие сообщения роняли отправку с ``TelegramBadRequest: can't parse
entities`` — в SQL-условиях и формулировках встречаются ``a < b`` и ``id <> 0``.
Все игры рендерят текст модели через общий ``safe_html_with_code``, поэтому
однотипные проверки сведены к параметризованным тестам: экран раунда, окна
раунда и разбор супервизора. Здесь же общие сквозные сценарии всех игр:
плашка «⏳», подпись модели и потеря FSM-контекста.
"""

from typing import Any

import pytest
from aiogram import Router
from helpers import (
    EventRouter,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
    make_fsm_context,
    make_storage_key,
)

from games.common import safe_html_with_code
from games.courage.ai import CourageFeedback, CourageRound
from games.courage.handler import CourageStates, courage_router
from games.courage.keyboards import CourageCb, courage_round_kb
from games.devils_advocate.ai import DevilCounter, DevilVerdict
from games.devils_advocate.handler import DevilsAdvocateStates, devils_advocate_router
from games.devils_advocate.keyboards import DevilCb
from games.echo.ai import EchoRound
from games.echo.handler import echo_router
from games.echo.keyboards import EchoCallback, EchoCb, echo_round_kb
from games.fort.ai import FortRound
from games.fort.handler import FortStates, fort_router
from games.fort.keyboards import FortCb, fort_menu_kb
from games.manipulation.ai import ManipulationRound
from games.manipulation.handler import ROUND_KEY as MANIPULATION_ROUND_KEY
from games.manipulation.handler import ManipulationStates, manipulation_router
from games.manipulation.keyboards import (
    ManipulationButton,
    ManipulationCallback,
    manipulation_round_kb,
)
from games.mozgoboynya.ai import MozgRound
from games.mozgoboynya.handler import MozgStates, mozg_router
from games.mozgoboynya.keyboards import MozgCb, mozg_round_kb
from games.riddle.ai import RiddleRound
from games.riddle.handler import RiddleStates, riddle_router
from games.riddle.keyboards import RiddleCb, riddle_menu_kb
from games.truth.ai import TruthRound
from games.truth.handler import truth_router
from games.truth.keyboards import TruthTopicCallback
from services.ai_client import format_model_footer

# Строка, в которой `<` и `>` ломали разметку Telegram.
TRICKY = "если a < b и id <> 0"
ESCAPED = "a &lt; b и id &lt;&gt; 0"

# Ключи генераторов, которые подменяются в сценариях раунда.
FORT_GENERATE = "games.fort.handler.generate_fort_riddle"
RIDDLE_GENERATE = "games.riddle.handler.generate_riddle"
MOZG_GENERATE = "games.mozgoboynya.handler.generate_mozg_round"
ECHO_GENERATE = "games.echo.handler.generate_echo_round"
COURAGE_GENERATE = "games.courage.handler.generate_courage_round"
MANIPULATION_GENERATE = "games.manipulation.handler.generate_manipulation_round"
DEVIL_COUNTER = "games.devils_advocate.handler.generate_devil_counter"
DEVIL_VERDICT = "games.devils_advocate.handler.generate_devil_verdict"
TRUTH_GENERATE = "games.truth.handler.generate_truth_round"
COURAGE_EVALUATE = "games.courage.handler.evaluate_courage_reply"
PLATE_AI_ERROR = RuntimeError("модель недоступна")

# Корректные раунды для проверки того, что плашка «⏳» убирается после успеха.
ROUND_ECHO = EchoRound(
    phrases=[TRICKY],
    options=[TRICKY],
    correct_index=0,
    explanation=TRICKY,
)
ROUND_COURAGE = CourageRound(
    client_phrase="к",
    hidden_contradiction="п",
    constraint="о",
    task="з",
)
ROUND_FORT = FortRound(riddle="Загадка", answer="Тень")
ROUND_RIDDLE = RiddleRound(title="Дело", question="Вопрос", answer="Ответ")
ROUND_MOZG = MozgRound(category="📦 Чёрный ящик", question="Вопрос", answer="Ответ")
ROUND_MANIPULATION = ManipulationRound(
    context="Ситуация",
    quote="Реплика",
    options=["Приём", "Долг"],
    correct_index=0,
    explanation="Разбор",
    healthy_reply="Мне это не подходит.",
)

ADVOCATE_ROUND: dict[str, Any] = {
    "devil_thesis": "Говорить «нет» коллегам нормально.",
    "devil_round_number": 1,
    "devil_history": ["Тезис игрока: тезис"],
    "devil_user_replies": [],
}

# Меню игры, куда ведёт подсказка после потери FSM-контекста.
STALE_MENU = {
    "echo": echo_round_kb,
    "courage": courage_round_kb,
    "fort": fort_menu_kb,
    "riddle": riddle_menu_kb,
    "mozg": mozg_round_kb,
    "manipulation": manipulation_round_kb,
}


# Параметры раунда экранирования: как вызвать раунд и сколько раз в нём
# встречается TRICKY. "message" — первая реплика-раунд (Адвокат ждёт текст).
ROUND_SCENARIOS: list[Any] = [
    pytest.param(
        fort_router,
        FORT_GENERATE,
        FortRound(riddle=TRICKY, answer="Ответ"),
        "callback",
        FortCb.START,
        {},
        1,
        id="fort-riddle",
    ),
    pytest.param(
        riddle_router,
        RIDDLE_GENERATE,
        RiddleRound(title="Дело", question=TRICKY, answer="Ответ"),
        "callback",
        RiddleCb.START,
        {},
        1,
        id="riddle-question",
    ),
    pytest.param(
        mozg_router,
        MOZG_GENERATE,
        MozgRound(category=TRICKY, question=TRICKY, answer="o"),
        "callback",
        MozgCb.START,
        {},
        2,
        id="mozg-question",
    ),
    pytest.param(
        echo_router,
        ECHO_GENERATE,
        EchoRound(
            phrases=[TRICKY],
            options=[TRICKY],
            correct_index=0,
            explanation=TRICKY,
        ),
        "callback",
        EchoCb.START,
        {},
        2,
        id="echo-round",
    ),
    pytest.param(
        courage_router,
        COURAGE_GENERATE,
        CourageRound(
            client_phrase=TRICKY,
            hidden_contradiction=TRICKY,
            constraint=TRICKY,
            task=TRICKY,
        ),
        "callback",
        CourageCb.START,
        {},
        3,
        id="courage-round",
    ),
    pytest.param(
        manipulation_router,
        MANIPULATION_GENERATE,
        ManipulationRound(
            context=TRICKY,
            quote=TRICKY,
            options=[TRICKY, "Долг"],
            correct_index=0,
            explanation=TRICKY,
            healthy_reply=TRICKY,
        ),
        "callback",
        ManipulationButton.START.cb,
        {},
        3,
        id="manipulation-round",
    ),
    pytest.param(
        truth_router,
        TRUTH_GENERATE,
        TruthRound(topic="🎬 Кино", statement=TRICKY, is_true=True, explanation="e"),
        "callback",
        TruthTopicCallback(topic="cinema").pack(),
        {"truth_topic": "🎬 Кино"},
        1,
        id="truth-statement",
    ),
    pytest.param(
        devils_advocate_router,
        DEVIL_COUNTER,
        DevilCounter(counter=TRICKY, weak_point=TRICKY),
        "message",
        "Тезис игрока",
        ADVOCATE_ROUND,
        2,
        id="devil-counter",
    ),
]


def test_safe_html_with_code_escapes_llm_tags() -> None:
    """Общий хелпер экранирует опасные теги модели и сравнения."""
    rendered = safe_html_with_code("<script>x</script> a < b и id <> 0")

    assert "&lt;script&gt;x&lt;/script&gt;" in rendered
    assert ESCAPED in rendered


def test_safe_html_with_code_keeps_bold_and_inline_code() -> None:
    """Заголовок LLM становится жирным, обратные кавычки — ``<code>``."""
    rendered = safe_html_with_code(
        "<b>Проблема:</b> поле `json_object` не валидируется, "
        "срабатывает <script>alert(1)</script>"
    )

    assert "<b>Проблема:</b>" in rendered
    assert "&lt;b&gt;" not in rendered
    assert "<code>json_object</code>" in rendered
    assert "`json_object`" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "<script>" not in rendered


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "<strong>Итог:</strong> поле `user_id` до пары, а дальше `<strong>` в",
            "<b>Итог:</b> поле <code>user_id</code> до пары, а дальше `<strong>` в",
            id="strong",
        ),
        pytest.param(
            "В поле `name` нужен `strip`",
            "В поле <code>name</code> нужен <code>strip</code>",
            id="two-inline",
        ),
        pytest.param(
            'Смотри ```json{"a": 1}``` внимательнее',
            'Смотри ```json{"a": 1}``` внимательнее',
            id="fence",
        ),
        pytest.param(
            "Код `<b>x</b>` и формула `a < b` в строке",
            "Код <code>&lt;b&gt;x&lt;/b&gt;</code> и формула "
            "<code>a &lt; b</code> в строке",
            id="code-inline-tags",
        ),
        pytest.param(
            "Верни ```json `a` и `b` ...```",
            "Верни ```json `a` и `b` ...```",
            id="fence-with-quotes",
        ),
    ],
)
def test_safe_html_with_code_handles_bold_and_fences(
    source: str,
    expected: str,
) -> None:
    """Фенсы не трогаются, а ``<strong>`` становится тем же ``<b>``."""
    assert safe_html_with_code(source) == expected


def test_safe_html_with_code_skips_unpaired_bold() -> None:
    """Одиночный ``<b>`` экранируется, а ``<strong>`` без пары — тоже."""
    assert safe_html_with_code("Начало <b>без пары") == "Начало &lt;b&gt;без пары"
    # Строку с одиночным ``<b>`` собираем из кусков: литерал с ним в исходнике
    # выглядит как разметка и сбивает редактор с толку.
    unpaired = "<strong>x</strong> и " + "<b>" + "y"
    assert safe_html_with_code(unpaired) == "<b>x</b> и &lt;b&gt;y"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("<p>Текст</p><p>Второй</p>", "Текст\n\nВторой", id="p"),
        pytest.param("Первая<br>Вторая", "Первая\nВторая", id="br"),
        pytest.param("Первая<BR />Вторая", "Первая\nВторая", id="br-upper"),
        pytest.param("Первая<br/>Вторая", "Первая\nВторая", id="br-slash"),
        pytest.param("<div>Один</div><div>Два</div>", "Один\n\nДва", id="div"),
    ],
)
def test_safe_html_with_code_turns_block_tags_into_line_breaks(
    source: str,
    expected: str,
) -> None:
    """Блочные теги LLM становятся переносами, а не видимыми ``&lt;p&gt;``."""
    rendered = safe_html_with_code(source)

    assert rendered == expected
    assert "&lt;p&gt;" not in rendered
    assert "&lt;br" not in rendered
    assert "&lt;/p&gt;" not in rendered
    assert "&lt;div&gt;" not in rendered


def test_safe_html_with_code_normalizes_paragraphs_and_keeps_sql() -> None:
    """Абзацы из ``<p>`` / ``<br>`` чистые, но ``a < b`` экранируется."""
    rendered = safe_html_with_code(
        "<p>Сравнение a < b</p><p>Второй<br>абзац id <> 0</p>"
    )

    assert rendered == "Сравнение a &lt; b\n\nВторой\nабзац id &lt;&gt; 0"
    assert "\n{3,}" not in rendered
    assert safe_html_with_code("<p>a</p>\n\n\n\n<p>b</p>") == "a\n\nb"


def test_safe_html_with_code_keeps_block_tags_inside_code() -> None:
    """Внутри ``<code>`` теги — часть листинга и не превращаются в переносы."""
    rendered = safe_html_with_code("<code>x <b> y</code> a < b")

    assert rendered == "<code>x &lt;b&gt; y</code> a &lt; b"


def test_safe_html_with_code_keeps_inline_code_inside_code() -> None:
    """Обратные кавычки внутри листинга остаются текстом, теги не вложатся."""
    assert safe_html_with_code("<code>QL `a`</code>") == "<code>QL `a`</code>"


@pytest.mark.parametrize(
    ("router", "target", "result", "kind", "event", "initial", "expected"),
    ROUND_SCENARIOS,
)
async def test_round_screen_escapes_llm_text(
    router: Router,
    target: str,
    result: Any,
    kind: str,
    event: str,
    initial: dict[str, Any],
    expected: int,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Текст LLM экранируется при показе раунда (счётчик вхождений)."""
    stub.async_function(target, result=result)
    state = fsm_context(initial)
    if kind == "callback":
        message = (await event_router.callback(router, event, state)).message
    else:
        await state.set_state(DevilsAdvocateStates.waiting_for_thesis)
        message = await event_router.message(router, event, state)

    text = message.answers[-1]
    assert ESCAPED in text
    assert text.count(ESCAPED) == expected


@pytest.mark.parametrize(
    ("router", "signal", "initial", "state", "target", "result", "expected"),
    [
        pytest.param(
            echo_router,
            EchoCallback(choice=0).pack(),
            {},
            None,
            None,
            None,
            3,
            id="echo-answer",
        ),
        pytest.param(
            fort_router,
            FortCb.GIVE_UP,
            {"fort_round": {"riddle": "r", "answer": TRICKY}},
            FortStates.solving,
            None,
            None,
            1,
            id="fort-give-up",
        ),
        pytest.param(
            manipulation_router,
            ManipulationButton.EXAMPLE.cb,
            {
                MANIPULATION_ROUND_KEY: {
                    "context": "к",
                    "quote": "ц",
                    "options": ["а", "б"],
                    "correct_index": 0,
                    "explanation": "э",
                    "healthy_reply": TRICKY,
                }
            },
            ManipulationStates.replying,
            None,
            None,
            1,
            id="manipulation-example",
        ),
        pytest.param(
            devils_advocate_router,
            DevilCb.FINISH,
            ADVOCATE_ROUND,
            DevilsAdvocateStates.debating,
            DEVIL_VERDICT,
            DevilVerdict(strong=TRICKY, weak=TRICKY, strong_reply=TRICKY),
            3,
            id="devil-verdict",
        ),
    ],
)
async def test_inner_round_screens_escape_llm_text(
    router: Router,
    signal: str,
    initial: dict[str, Any],
    state: Any,
    target: str | None,
    result: Any,
    expected: int,
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Внутренние окна раунда (ответ, сдача, пример) тоже экранируют текст."""
    if target is not None:
        stub.async_function(target, result=result)
    context = fsm_context(initial, state)
    if router is echo_router:
        # Фразы в сообщении не показываются: остаются разбор, выбор и верный ответ.
        await context.update_data(
            echo_round={
                "phrases": [],
                "options": [TRICKY],
                "correct_index": 0,
                "explanation": TRICKY,
            }
        )

    pressed = await event_router.callback(router, signal, context)

    assert pressed.message.answers[-1].count(ESCAPED) == expected


async def test_courage_feedback_escapes_llm_fields(
    event_router: EventRouter,
    stub: Stubber,
    fsm_context: FsmContextFactory,
) -> None:
    """Разбор и пример супервизора «Тренажёра смелости» экранируются."""
    state = fsm_context(
        {
            "courage_round": {
                "client_phrase": "к",
                "hidden_contradiction": TRICKY,
                "constraint": "о",
                "task": "з",
            }
        },
        CourageStates.waiting_reply,
    )
    stub.async_function(
        COURAGE_EVALUATE,
        result=CourageFeedback(
            unexpectedness=7,
            contradiction_hit=8,
            contact_dosage=6,
            review=TRICKY,
            example_reply=TRICKY,
        ),
    )

    message = await event_router.message(courage_router, "мой ответ", state)

    assert message.answers[-1].count(ESCAPED) == 3


# ---------------------------------------------------------------------------
# Сквозные сценарии для всех игр: плашка «⏳», подпись модели и потеря FSM
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("router", "target", "result", "signal"),
    [
        pytest.param(echo_router, ECHO_GENERATE, ROUND_ECHO, EchoCb.START, id="echo"),
        pytest.param(
            courage_router,
            COURAGE_GENERATE,
            ROUND_COURAGE,
            CourageCb.START,
            id="courage",
        ),
        pytest.param(fort_router, FORT_GENERATE, ROUND_FORT, FortCb.START, id="fort"),
        pytest.param(
            riddle_router, RIDDLE_GENERATE, ROUND_RIDDLE, RiddleCb.START, id="riddle"
        ),
        pytest.param(mozg_router, MOZG_GENERATE, ROUND_MOZG, MozgCb.START, id="mozg"),
        pytest.param(
            manipulation_router,
            MANIPULATION_GENERATE,
            ROUND_MANIPULATION,
            ManipulationButton.START.cb,
            id="manipulation",
        ),
    ],
)
async def test_start_removes_status_plate(
    router: Router,
    target: str,
    result: Any,
    signal: str,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
    stub: Stubber,
) -> None:
    """Плашка «⏳» удаляется и при успехе генерации, и при ошибке ИИ."""
    message = FakeMessage()
    stub.async_function(target, result=result)

    await event_router.callback(router, signal, fsm_context(), message)

    assert message.deleted == 1
    assert message.answers[0]  # статус генерации ушёл игроку

    failed_message = FakeMessage()
    stub.async_function(target, error=PLATE_AI_ERROR)

    with pytest.raises(RuntimeError):
        await event_router.callback(router, signal, fsm_context(), failed_message)

    assert failed_message.deleted == 1


@pytest.mark.parametrize(
    ("model_name", "expected"),
    [
        pytest.param(
            "primary/test-model",
            "🤖 <code>primary/test-model</code>",
            id="model",
        ),
        pytest.param("", "", id="no-model"),
    ],
)
def test_format_model_footer_shows_model_only_when_known(
    model_name: str, expected: str
) -> None:
    """Подпись модели есть только при известном названии и пуста без него."""
    assert format_model_footer(model_name) == (f"\n\n{expected}" if model_name else "")


# Действие внутри раунда, которое должно ответить «раунд устарел» без FSM.
STALE_SCENARIOS: list[Any] = [
    pytest.param(
        echo_router, "callback", EchoCallback(choice=0).pack(), None, "устарел", "echo"
    ),
    pytest.param(
        courage_router,
        "message",
        "мой ответ",
        CourageStates.waiting_reply,
        "устарел",
        "courage",
    ),
    pytest.param(
        fort_router, "message", "Тень", FortStates.solving, "устарела", "fort"
    ),
    pytest.param(
        riddle_router, "message", "версия", RiddleStates.solving, "не найдено", "riddle"
    ),
    pytest.param(
        mozg_router, "message", "версия", MozgStates.solving, "устарел", "mozg"
    ),
    pytest.param(
        manipulation_router,
        "callback",
        ManipulationCallback(choice=0).pack(),
        None,
        "устарел",
        "manipulation",
    ),
]


@pytest.mark.parametrize(
    ("router", "kind", "event", "state", "expected", "game"),
    STALE_SCENARIOS,
)
async def test_stale_round_does_not_break_game(
    router: Router,
    kind: str,
    event: str,
    state: Any,
    expected: str,
    game: str,
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Потерянный FSM-контекст даёт подсказку и выход в меню игры, а не падение."""
    context = fsm_context({}, state)
    if kind == "callback":
        pressed = await event_router.callback(router, event, context)
        text = pressed.message.answers[-1]
        markup = pressed.message.answer_markups[-1]
    else:
        message = await event_router.message(router, event, context)
        text = message.answers[-1]
        markup = message.answer_markups[-1]

    assert expected in text
    assert await context.get_state() is None
    assert callbacks_of(markup) == callbacks_of(STALE_MENU[game]())


async def test_lost_context_keeps_history(
    event_router: EventRouter,
) -> None:
    """Сброс раунда после потери FSM не затирает накопленную историю."""
    context = make_fsm_context(
        make_storage_key(),
        {"fort_round": {"riddle": "r", "answer": "a"}, "fort_history": ["Тень"]},
    )

    await event_router.callback(fort_router, FortCb.GIVE_UP, context)

    data = await context.get_data()
    assert data["fort_history"] == ["Тень"]
    assert data["fort_round"] is not None
