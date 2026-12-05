"""Тесты игры «🐞 QA по базе знаний»: клавиатуры, раунды через роутер и копилка."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Router, types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FsmContextFactory,
    Stubber,
    assert_history_extended,
    callbacks_of,
    texts_of,
)

import games.qa.ai as qa_ai
from common_keyboards import ItLevelCallback, MainCb
from games.common import (
    IT_LEVEL_DIRECTIVE_RULE,
    IT_LEVEL_KEY,
    ItLevel,
    build_level_hint,
)
from games.qa import handler as qa_handler
from games.qa.ai import (
    MAX_SECTION_CHARS,
    QaQuestion,
    QaVerdict,
    check_qa_answer,
    generate_qa_question,
    verdict_label,
)
from games.qa.handler import QaStates, qa_router
from games.qa.kb_loader import (
    EMPTY_KB_MESSAGE,
    KB_PATH,
    MIN_CONTENT_LENGTH,
    KbSection,
    load_kb_sections,
    parse_kb,
)
from games.qa.keyboards import (
    QaButton,
    QaCb,
    qa_finished_kb,
    qa_menu_kb,
    qa_topics_kb,
    saved_button,
)

# Пример документа в том же стиле, что и data/qa_kb.md: оглавление, блок кода
# и служебные пустые заголовки не должны превращаться в разделы.
SAMPLE_KB = """\
# Оглавление

- [Теория тестирования](#теория)
- [Пирамида тестирования](#пирамида)

1. # Теория тестирования

   1. ## Виды тестирования

* **Дымовое (Smoke):** быстрая проверка критического функционала после сборки.
* **Регрессионное (Regression):** повторная проверка функционала после изменений.
2. ## SQL против NoSQL

```sql
-- комментарий внутри кода не должен стать заголовком
SELECT 1;
```

## Короткий блок

мало текста

3. ### Очень длинная тема про HTTP-коды

| Код | Значение |
| :-- | :-- |
| 401 | Пользователь не аутентифицирован |
| 403 | Пользователь известен, но прав нет |
"""

# Данные раунда в FSM для проверки карточки копилки.
ROUND_DATA: dict[str, str] = {
    "topic": "HTTP-статусы",
    "question": "Почему 401 и 403 — разные коды?",
    "answer": "401 — нет аутентификации, 403 — нет прав.",
    "model_name": "primary/test-model",
}

# Функции модулей, которые подменяются в сценариях.
LOAD_KB = "games.qa.handler.load_kb_sections"
ASK_QUESTION = "games.qa.handler._ask_question"
GENERATE = "games.qa.handler.generate_qa_question"


def _make_save_callback(user_id: int) -> MagicMock:
    """Мок нажатия «💾 В копилку»: свой бот, сообщение и ответ колбэка."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.from_user = MagicMock(spec=types.User)
    callback.from_user.id = user_id
    callback.bot = MagicMock()
    callback.bot.send_message = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.edit_reply_markup = AsyncMock()
    return callback


# ---------------------------------------------------------------------------
# 1. Парсер конспекта, модели и клавиатуры
# ---------------------------------------------------------------------------


def test_parse_kb_splits_sections_and_skips_noise() -> None:
    """Оглавление, код и короткие блоки не мешают разбору настоящих разделов."""
    sections = parse_kb(SAMPLE_KB)
    titles = [section.title for section in sections]

    assert titles == [
        "Виды тестирования",
        "SQL против NoSQL",
        "Очень длинная тема про HTTP-коды",
    ]
    # Строка из SQL-кода осталась содержанием, а не заголовком.
    assert "-- комментарий внутри кода" in sections[1].content
    assert "[Тема два]" not in "\n".join(section.content for section in sections)


def test_load_kb_sections_reads_project_kb() -> None:
    """Реальная база знаний проекта разбирается в десятки непустых разделов."""
    sections = load_kb_sections()

    assert len(sections) > 10
    assert all(len(section.content) >= MIN_CONTENT_LENGTH for section in sections)
    assert any("Python" in section.content for section in sections)


def test_load_kb_sections_returns_empty_on_missing_file(tmp_path: Path) -> None:
    """Без файла база знаний — пустой список, а не исключение."""
    assert KB_PATH.is_file()
    assert load_kb_sections(tmp_path / "no_such_kb.md") == []


async def test_generate_qa_question_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Модель получает тему раздела и запрет повторов в JSON модели."""
    client = fake_ai(
        [
            {
                "topic": "Идемпотентность",
                "question": "Что произойдёт при повторном DELETE?",
                "answer": "Состояние сервера не изменится.",
            }
        ],
        model_name="primary/test-model",
    )
    stub.value("games.qa.ai.pick_seed_word", lambda: "мост")

    section = KbSection(title="HTTP-методы", content="DELETE идемпотентен.")
    question = await generate_qa_question(
        section,
        exclude_questions=["старый вопрос"],
    )

    call = client.calls[0]
    # Тему задаёт генератор по разделу базы знаний, а не ответ модели.
    assert question.topic == section.title == "HTTP-методы"
    assert question.question.startswith("Что произойдёт")
    assert question.model_name == "primary/test-model"
    assert "«мост»" in call.user_prompt
    assert "СТРОГИЙ ЗАПРЕТ" in call.user_prompt


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            {"is_correct": "false", "is_partial": "да", "reply": "Хорошее начало."},
            (False, True),
            id="partial",
        ),
        pytest.param(
            {"is_correct": True, "is_partial": True, "reply": "Отлично!"},
            (True, False),
            id="correct-wins",
        ),
    ],
)
async def test_check_qa_answer_parses_verdict(
    payload: dict[str, object],
    expected: tuple[bool, bool],
    fake_ai: FakeAiInstaller,
) -> None:
    """Флаги вердикта разбираются общим parse_bool; верный > частичного."""
    fake_ai([payload])

    verdict = await check_qa_answer(
        question="Зачем нужен индекс?",
        reference_answer="Индекс ускоряет чтение.",
        user_answer="Чтобы быстрее искать",
    )

    assert isinstance(verdict, QaVerdict)
    assert (verdict.is_correct, verdict.is_partial) == expected
    assert verdict.reply == payload["reply"]


async def test_generate_qa_question_trims_long_section(
    fake_ai: FakeAiInstaller,
) -> None:
    """В промпт уходит не более ``MAX_SECTION_CHARS`` символов раздела."""
    client = fake_ai([{"topic": "Тема", "question": "Вопрос?", "answer": "Эталон."}])
    section = KbSection(
        title="Большой раздел",
        content="x" * (MAX_SECTION_CHARS + 500),
    )

    await generate_qa_question(section)

    prompt = client.calls[0].user_prompt
    assert "x" * MAX_SECTION_CHARS in prompt
    assert "x" * (MAX_SECTION_CHARS + 1) not in prompt


def test_qa_system_prompts_are_level_neutral() -> None:
    """Системные промпты без описаний уровней: планка задаётся только ``ItLevel``."""
    written_levels = ("Junior", "Middle", "Senior")

    for prompt in (
        qa_ai.SYSTEM_QA_GEN_PROMPT,
        qa_ai.SYSTEM_QA_CHECK_PROMPT,
    ):
        assert IT_LEVEL_DIRECTIVE_RULE in prompt
        assert not any(level in prompt for level in written_levels)

    assert "опытный QA Engineer" in qa_ai.SYSTEM_QA_GEN_PROMPT
    assert "опытный QA Engineer" in qa_ai.SYSTEM_QA_CHECK_PROMPT
    assert "Не ограничивайся практическими кейсами" in qa_ai.SYSTEM_QA_GEN_PROMPT
    assert "Не снижай оценку за отсутствие подробностей" in qa_ai.SYSTEM_QA_CHECK_PROMPT


async def test_process_qa_answer_passes_level_from_fsm(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Проверка ответа QA получает уровень из ``it_level`` в FSM."""
    levels: list[ItLevel] = []

    async def fake_check(
        question: str,
        reference_answer: str,
        user_answer: str,
        *,
        temperature: float = 0.2,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> QaVerdict:
        levels.append(level)
        return QaVerdict(True, False, "Точно по делу.")

    stub.value(CHECK, fake_check)
    state = fsm_context(
        {qa_handler.ROUND_KEY: ROUND_DATA, IT_LEVEL_KEY: ItLevel.JUNIOR},
        QaStates.answering,
    )

    await event_router.message(qa_router, "Мой ответ", state)

    assert levels == [ItLevel.JUNIOR]


async def test_generate_and_check_qa_use_level(
    fake_ai: FakeAiInstaller,
) -> None:
    """Директива уровня уезжает и в генерацию вопроса, и в проверку ответа."""
    client = fake_ai(
        [
            {"topic": "Тема", "question": "Вопрос?", "answer": "Эталон."},
            {"is_correct": True, "is_partial": False, "reply": "ok"},
        ]
    )

    await generate_qa_question(
        KbSection(title="Тема", content="Текст"), level=ItLevel.JUNIOR
    )
    await check_qa_answer(
        question="Вопрос?",
        reference_answer="Эталон.",
        user_answer="Ответ",
        level=ItLevel.SENIOR,
    )

    assert build_level_hint(ItLevel.JUNIOR) in client.calls[0].user_prompt
    assert build_level_hint(ItLevel.SENIOR) in client.calls[1].user_prompt


# ---------------------------------------------------------------------------
# 2. Уровень сложности: меню игры, переключение и копилка
# ---------------------------------------------------------------------------


def test_qa_menu_kb_adds_level_row() -> None:
    """Меню QA содержит ряд уровней с сигналами своего экрана (``qa``)."""
    callbacks = callbacks_of(qa_menu_kb())

    assert {
        ItLevelCallback(level=level, scope="qa").pack() for level in ItLevel
    } <= callbacks
    assert "✅ 🟡 Middle" in texts_of(qa_menu_kb())


async def test_open_qa_shows_level(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Стартовая карточка QA показывает сохранённый уровень сложности."""
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(qa_router, MainCb.IT_QA_KB, state)

    assert "🔴 Senior" in pressed.message.answers[-1]


async def test_switch_qa_level_saves_and_redraws(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
) -> None:
    """Клик по уровню в меню QA сохраняет его в FSM и правит стартовую карточку."""
    state = fsm_context()
    signal = ItLevelCallback(level=ItLevel.JUNIOR, scope="qa").pack()

    pressed = await event_router.callback(qa_router, signal, state)

    assert (await state.get_data())[IT_LEVEL_KEY] == ItLevel.JUNIOR
    assert "🟢 Junior" in pressed.message.edits[-1]
    assert "✅ 🟢 Junior" in texts_of(pressed.message.markups[-1])


async def test_ask_question_passes_level_and_shows_it(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
    stub: Stubber,
) -> None:
    """Раунд генерирует вопрос под сохранённый уровень и подписывает его."""
    levels: list[ItLevel] = []

    async def fake_generate(
        section: KbSection,
        exclude_questions: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> QaQuestion:
        levels.append(level)
        return QaQuestion(topic="SQL", question="Вопрос?", answer="Эталон.")

    stub.value(GENERATE, fake_generate)
    stub.value(
        LOAD_KB,
        lambda: [KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH)],
    )
    state = fsm_context({IT_LEVEL_KEY: ItLevel.SENIOR})

    pressed = await event_router.callback(qa_router, QaCb.START, state)

    assert levels == [ItLevel.SENIOR]
    assert "🎯 <b>Уровень:</b> 🔴 Senior" in pressed.message.answers[-1]


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(QaVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(QaVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(QaVerdict(False, False, "ok")).startswith("❌")


def test_qa_topics_kb_has_only_navigation() -> None:
    """Клавиатура тем компактная: старт по всей базе и возврат в меню игры."""
    markup = qa_topics_kb()

    assert callbacks_of(markup) == {QaCb.START, MainCb.IT_QA_KB}


def test_qa_finished_kb_hides_save_button_for_players() -> None:
    """У обычного игрока кнопки копилки нет, навигация сохранена."""
    callbacks = callbacks_of(qa_finished_kb())

    assert QaCb.SAVE not in callbacks
    assert {QaCb.START, QaCb.TOPICS, MainCb.IT_QA_KB} <= callbacks


def test_qa_finished_kb_shows_save_button_for_admin() -> None:
    """Владельцу доступна копилка, а в закреплённой теме — «➡️ Ещё по теме»."""
    admin_markup = qa_finished_kb(can_save=True)
    assert callbacks_of(admin_markup) == {
        QaCb.SAVE,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.IT_QA_KB,
    }
    assert QaButton.SAVE.text in texts_of(admin_markup)

    in_topic_callbacks = callbacks_of(qa_finished_kb(can_save=True, in_topic=True))
    assert QaCb.NEXT in in_topic_callbacks
    # Повторно отправленный вопрос помечает кнопку как «✅ Сохранено».
    saved_markup = qa_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(admin_markup)
    assert saved_button(QaCb.SAVE).text in texts_of(saved_markup)
    assert QaButton.SAVE.text not in texts_of(saved_markup)


# ---------------------------------------------------------------------------
# 3. Выбор темы и запуск раунда через event_router
# ---------------------------------------------------------------------------


async def test_choose_topic_sends_numbered_list_and_waits_for_number(
    fsm_state: FSMContext,
    event_router: EventRouter,
    stub: Stubber,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список и ждёт номер в чате."""
    sections = [
        KbSection(title="HTTP-коды", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL <индексы>", content="x" * MIN_CONTENT_LENGTH),
    ]
    stub.value(LOAD_KB, lambda: sections)

    pressed = await event_router.callback(qa_router, QaCb.TOPICS, fsm_state)

    # ТОПИКИ сохраняются по порядку: так номер темы в чате даёт точную тему.
    state = await fsm_state.get_data()
    assert state[qa_handler.TOPICS_KEY] == ["HTTP-коды", "SQL <индексы>"]
    assert await fsm_state.get_state() == QaStates.choosing_topic.state
    text = pressed.message.answers[-1]
    assert "1. HTTP-коды" in text
    # Название экранируется: `<` из заголовка не ломает HTML.
    assert "2. SQL &lt;индексы&gt;" in text
    assert "✍️ <b>Введи номер темы в чат (от 1 до 2):</b>" in text
    # Сетки кнопок-номеров больше нет: только навигация.
    markup = pressed.message.answer_markups[-1]
    assert {QaCb.START, MainCb.IT_QA_KB} == callbacks_of(markup)


async def test_choose_topic_reports_empty_kb(
    fsm_state: FSMContext,
    event_router: EventRouter,
    stub: Stubber,
) -> None:
    """Пустая база знаний — сообщение EMPTY_KB_MESSAGE вместо списка тем."""
    stub.value(LOAD_KB, list)

    pressed = await event_router.callback(qa_router, QaCb.TOPICS, fsm_state)

    assert (await fsm_state.get_data()).get(qa_handler.TOPICS_KEY) is None
    assert await fsm_state.get_state() is None
    assert pressed.message.answers[-1] == qa_handler.EMPTY_KB_MESSAGE


async def test_topic_number_launches_question_of_selected_section(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер темы в чате превращается в раздел конспекта и закрепляет тему."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        message: types.Message,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value(LOAD_KB, lambda: sections)
    stub.value(ASK_QUESTION, fake_ask_question)
    state = fsm_context(
        {qa_handler.TOPICS_KEY: ["Теория тестирования", "SQL"]},
        QaStates.choosing_topic,
    )

    await event_router.message(qa_router, "2", state)

    assert asked == [sections[1]]
    assert (await state.get_data())[qa_handler.PINNED_TOPIC_KEY] == "SQL"


@pytest.mark.parametrize("entered", ["тема", "0", "3", "-1"])
async def test_topic_number_rejects_bad_input(
    entered: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Текст или номер вне диапазона 1..len(titles) не запускает вопрос."""
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        message: types.Message,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    stub.value(LOAD_KB, lambda: sections)
    stub.value(ASK_QUESTION, fake_ask_question)
    state = fsm_context(
        {qa_handler.TOPICS_KEY: ["Теория тестирования", "SQL"]},
        QaStates.choosing_topic,
    )

    message = await event_router.message(qa_router, entered, state)

    assert asked == []
    assert (
        "Введи номер темы числом от 1 до 2 или выбери кнопку ниже:"
        in (message.answers[-1])
    )
    assert callbacks_of(message.answer_markups[-1]) == callbacks_of(qa_topics_kb())
    # Ввод не по формату оставляет игрока в выборе темы: можно попробовать снова.
    assert await state.get_state() == QaStates.choosing_topic.state


async def test_next_and_start_round_switch_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«➡️ Ещё по теме» держит закрепление, «🎲 По всей базе» его сбрасывает."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        message: types.Message,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value(LOAD_KB, lambda: sections)
    stub.value(ASK_QUESTION, fake_ask_question)
    state = fsm_context({qa_handler.PINNED_TOPIC_KEY: "SQL"})

    await event_router.callback(qa_router, QaCb.NEXT, state)
    await event_router.callback(qa_router, QaCb.START, state)

    assert asked == [sections[1], None]
    assert (await state.get_data())[qa_handler.PINNED_TOPIC_KEY] is None


@pytest.fixture
def router() -> Router:
    """Роутер QA: фильтры ``F.data`` и FSM работают как в бою."""
    return qa_router


async def test_start_round_picks_random_section_when_none_passed(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
    stub: Stubber,
) -> None:
    """«🎲 По всей базе» без закреплённой темы берёт случайный раздел, а не падает."""
    sections = [KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH)]
    generated: list[KbSection | None] = []

    async def fake_generate(
        section: KbSection,
        exclude_questions: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> QaQuestion:
        generated.append(section)
        return QaQuestion(topic="SQL", question="Вопрос?", answer="Эталон.")

    stub.value(GENERATE, fake_generate)
    stub.value(LOAD_KB, lambda: sections)

    pressed = await event_router.callback(qa_router, QaCb.START, fsm_context())

    assert generated == [sections[0]]
    assert "Вопрос?" in pressed.message.answers[-1]


async def test_start_round_reports_empty_kb(
    event_router: EventRouter,
    fsm_context: FsmContextFactory,
    stub: Stubber,
) -> None:
    """«🎲 По всей базе» при пустой базе показывает сообщение вместо вопроса."""
    generate = stub.async_function(GENERATE)
    stub.value(LOAD_KB, list)

    pressed = await event_router.callback(qa_router, QaCb.START, fsm_context())

    generate.assert_not_awaited()
    assert pressed.message.answers[-1] == EMPTY_KB_MESSAGE


async def test_ask_question_excludes_asked_questions(
    router: Router,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Раунд передаёт историю вопросов в exclude_questions и пополняет её."""
    captured: dict[str, list[str]] = {}

    async def fake_generate(
        section: KbSection,
        exclude_questions: list[str] | None = None,
        *,
        temperature: float = 0.9,
        level: ItLevel = ItLevel.MIDDLE,
    ) -> QaQuestion:
        captured["excluded"] = list(exclude_questions or [])
        return QaQuestion(
            topic="SQL",
            question="Что такое индекс?",
            answer="Структура для ускорения поиска.",
        )

    stub.value(GENERATE, fake_generate)
    stub.value(
        LOAD_KB,
        lambda: [KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH)],
    )
    state = fsm_context(
        {
            qa_handler.PINNED_TOPIC_KEY: "SQL",
            qa_handler.QUESTIONS_HISTORY_KEY: ["Что такое первичный ключ?"],
        }
    )

    pressed = await event_router.callback(qa_router, QaCb.NEXT, state)

    assert captured["excluded"] == ["Что такое первичный ключ?"]
    await assert_history_extended(
        state,
        qa_handler.QUESTIONS_HISTORY_KEY,
        ["Что такое первичный ключ?"],
        "Что такое индекс?",
    )
    assert "Что такое индекс?" in pressed.message.answers[-1]
    # В закреплённой теме клавиатура ответа предлагает «➡️ Ещё по теме».
    assert callbacks_of(pressed.message.answer_markups[-1]) == {
        QaCb.SHOW_ANSWER,
        QaCb.NEXT,
        QaCb.START,
        MainCb.IT_QA_KB,
    }


# ---------------------------------------------------------------------------
# 4. Проверка ответа: вердикт и всегда показанный эталон
# ---------------------------------------------------------------------------


CHECK = "games.qa.handler.check_qa_answer"


@pytest.mark.parametrize(
    ("verdict", "header"),
    [
        pytest.param(QaVerdict(True, False, "Точно по делу."), "✅ Верно", id="ok"),
        pytest.param(
            QaVerdict(False, True, "Есть верные мысли."),
            "🟡 Частично верно",
            id="partial",
        ),
        pytest.param(
            QaVerdict(False, False, "Мимо."),
            "❌ Неверно",
            id="wrong",
        ),
    ],
)
async def test_process_qa_answer_always_shows_reference(
    verdict: QaVerdict,
    header: str,
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """При любом вердикте рядом с разбором ИИ показывается эталонный ответ."""
    stub.async_function(CHECK, result=verdict)
    state = fsm_context({qa_handler.ROUND_KEY: ROUND_DATA}, QaStates.answering)

    message = await event_router.message(qa_router, "Мой ответ", state)

    text = message.answers[-1]
    assert text.startswith(header)
    assert verdict.reply in text
    assert "📖 <b>Эталонный разбор:</b>" in text
    assert ROUND_DATA["answer"] in text
    # Эталон уже показан: раунд закрыт, состояние снято.
    assert await state.get_state() is None
    data = await state.get_data()
    assert data[qa_handler.ANSWER_SHOWN_KEY] is True
    assert data[qa_handler.REVIEW_KEY] == verdict.reply


async def test_process_qa_answer_escapes_reference_html(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Эталон из LLM с `<`/`>` в ответе на проверку экранируется."""
    tricky = "<code>SELECT * FROM t WHERE a > 1;</code> разбор"
    stub.async_function(CHECK, result=QaVerdict(True, False, "a < b — ок"))
    state = fsm_context(
        {qa_handler.ROUND_KEY: {**ROUND_DATA, "answer": tricky}},
        QaStates.answering,
    )

    message = await event_router.message(qa_router, "ответ", state)

    text = message.answers[-1]
    assert "<code>SELECT * FROM t WHERE a &gt; 1;</code> разбор" in text
    assert "a &lt; b — ок" in text


# ---------------------------------------------------------------------------
# 5. Копилка и HTML-безопасность
# ---------------------------------------------------------------------------


async def test_save_qa_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)

    await qa_handler.save_qa_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_qa_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await qa_handler.save_qa_card(callback, fsm_context())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        qa_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )


async def test_save_qa_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Владелец отправляет карточку с вопросом, эталоном и разбором ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            qa_handler.ROUND_KEY: ROUND_DATA,
            qa_handler.REVIEW_KEY: "Не хватило термина «идемпотентность».",
        }
    )

    await qa_handler.save_qa_card(callback, state)

    kwargs = callback.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == "-100777"
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["disable_notification"] is True
    card: str = kwargs["text"]
    level_card = f"{qa_handler.SAVE_CARD_TAG} · {ItLevel.MIDDLE.tag}"
    assert card.startswith(level_card)
    assert ROUND_DATA["question"] in card
    assert ROUND_DATA["answer"] in card
    assert "Разбор ответа ИИ" in card
    # Кнопка меняется на «✅ Сохранено», игроку приходит подтверждение.
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(QaCb.SAVE).text in texts_of(saved_markup)
    assert QaButton.SAVE.text not in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_save_qa_card_tags_level(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Тег карточки копилки содержит выбранный уровень: «#qa_база · Senior»."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            qa_handler.ROUND_KEY: ROUND_DATA,
            IT_LEVEL_KEY: ItLevel.SENIOR,
        }
    )

    await qa_handler.save_qa_card(callback, state)

    card: str = callback.bot.send_message.await_args.kwargs["text"]
    assert card.startswith("#qa_база · Senior")


async def test_show_reference_and_save_card_escape_comparisons(
    router: Router,
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
    event_router: EventRouter,
) -> None:
    """Эталон с `<`/`>` экранируется и в разборе, и в карточке копилки."""
    tricky = "<code>SELECT * FROM t WHERE a > 1 AND b <> 0;</code> разбор"
    round_data = {
        "topic": "SQL-запросы",
        "question": "Как выбрать a > 1?",
        "answer": tricky,
    }

    # Показ эталона в чате: парные теги кода сохраняются, операторы экранируются.
    pressed = await event_router.callback(
        router, QaCb.SHOW_ANSWER, fsm_context({qa_handler.ROUND_KEY: round_data})
    )

    text: str = pressed.message.answers[-1]
    assert "<code>SELECT * FROM t WHERE a &gt; 1 AND b &lt;&gt; 0;</code>" in text
    assert "a > 1 AND" not in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        qa_finished_kb()
    )

    # Карточка копилки экранирует и эталон, и разбор ИИ.
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = fsm_context(
        {
            qa_handler.ROUND_KEY: round_data,
            qa_handler.REVIEW_KEY: "a < b указано неверно",
        }
    )

    await qa_handler.save_qa_card(callback, state)

    card: str = callback.bot.send_message.await_args.kwargs["text"]
    assert "a &gt; 1" in card and "b &lt;&gt; 0" in card
    assert "a &lt; b" in card
    assert "<b>Эталонный разбор:</b>" in card
