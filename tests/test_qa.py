"""Тесты игры «🐞 QA по базе знаний»: парсер конспекта, модели JSON и клавиатуры."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types
from aiogram.fsm.context import FSMContext
from helpers import (
    EventRouter,
    FakeAiInstaller,
    FakeMessage,
    FsmContextFactory,
    Stubber,
    callbacks_of,
    make_callback_query,
    message_of,
    texts_of,
)

from common_keyboards import MainButton, MainCb
from games.qa import handler as qa_handler
from games.qa.ai import (
    QaQuestion,
    QaVerdict,
    check_qa_answer,
    generate_qa_question,
    verdict_label,
)
from games.qa.handler import qa_router
from games.qa.kb_loader import (
    KB_PATH,
    MIN_CONTENT_LENGTH,
    KbSection,
    load_kb_sections,
    parse_kb,
)
from games.qa.keyboards import (
    QaButton,
    QaCb,
    QaTopicCallback,
    qa_finished_kb,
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

###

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
    # Короткий блок (< MIN_CONTENT_LENGTH) отброшен.
    assert all("Короткий блок" not in title for title in titles)


def test_parse_kb_ignores_toc_links() -> None:
    """Пункты оглавления со ссылками не считаются заголовками."""
    text = (
        "# Раздел\n\n"
        "- [Тема один](#тема-один)\n"
        "- [Тема два](#тема-два)\n\n"
        "Подробное описание темы, достаточное для генерации вопроса по конспекту.\n"
    )
    sections = parse_kb(text)

    assert len(sections) == 1
    assert sections[0].title == "Раздел"
    assert "[Тема один]" not in sections[0].content


def test_load_kb_sections_reads_project_kb() -> None:
    """Реальная база знаний проекта разбирается в десятки непустых разделов."""
    sections = load_kb_sections()

    assert len(sections) > 10
    assert all(len(section.content) >= MIN_CONTENT_LENGTH for section in sections)
    assert any(
        "Python" in section.title or "Python" in section.content for section in sections
    )


def test_load_kb_sections_returns_empty_on_missing_file(tmp_path: Path) -> None:
    """Без файла база знаний — пустой список, а не исключение."""
    assert KB_PATH.is_file()
    assert load_kb_sections(tmp_path / "no_such_kb.md") == []


async def test_generate_qa_question_builds_model(
    fake_ai: FakeAiInstaller,
    stub: Stubber,
) -> None:
    """Ответ LLM превращается в QaQuestion с темой, вопросом и эталоном."""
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
    question = await generate_qa_question(section, exclude_questions=["старый вопрос"])

    call = client.calls[0]
    assert isinstance(question, QaQuestion)
    assert question.topic == "Идемпотентность"
    assert question.question.startswith("Что произойдёт")
    assert question.answer
    assert question.model_name == "primary/test-model"
    assert "HTTP-методы" in call.user_prompt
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


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(QaVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(QaVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(QaVerdict(False, False, "ok")).startswith("❌")


# Данные раунда в FSM для проверки карточки копилки.
ROUND_DATA: dict[str, str] = {
    "topic": "HTTP-статусы",
    "question": "Почему 401 и 403 — разные коды?",
    "answer": "401 — нет аутентификации, 403 — нет прав.",
    "model_name": "primary/test-model",
}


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


def test_qa_buttons_declare_required_texts() -> None:
    """Все обязательные кнопки раунда объявлены и ведут на свои сигналы."""
    assert {
        QaButton.SHOW_ANSWER.text,
        QaButton.NEXT_IN_TOPIC.text,
        QaButton.START.text,
        QaButton.TOPICS.text,
        MainButton.BACK_TO_IT.text,
    } <= {button.text for button in QaButton} | {button.text for button in MainButton}
    # У кнопки стартового раунда один сигнал и один стиль в любом контексте.
    assert QaButton.START.cb == QaCb.START
    # Открытие игры из меню и старт раунда — разные сигналы.
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES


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

    # «🎲 По всей базе» при закреплённой теме превращается в «➡️ Ещё по теме».
    in_topic_callbacks = callbacks_of(qa_finished_kb(can_save=True, in_topic=True))
    assert in_topic_callbacks == {
        QaCb.SAVE,
        QaCb.NEXT,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.IT_QA_KB,
    }
    # Повторно отправленный вопрос помечает кнопку как «✅ Сохранено».
    saved_markup = qa_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(admin_markup)
    assert {saved_button(QaCb.SAVE).text, QaButton.NEXT_IN_TOPIC.text} & texts_of(
        saved_markup
    ) == {saved_button(QaCb.SAVE).text}
    # У игрока без темы — та же навигация, только без копилки и «Ещё по теме».
    assert callbacks_of(qa_finished_kb(in_topic=True)) == {
        QaCb.NEXT,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.IT_QA_KB,
    }


async def test_save_qa_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)
    state = fsm_context()

    await qa_handler.save_qa_card(callback, state)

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
    """Владелец отправляет карточку с темой, вопросом, эталоном и разбором ИИ."""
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
    assert card.startswith("#qa_база")
    assert ROUND_DATA["topic"] in card
    assert ROUND_DATA["question"] in card
    assert ROUND_DATA["answer"] in card
    assert "Разбор ответа ИИ" in card
    # Кнопка меняется на «✅ Сохранено», игроку приходит подтверждение.
    saved_markup = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
    assert saved_button(QaCb.SAVE).text in texts_of(saved_markup)
    assert QaButton.SAVE.text not in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_qa_reference_and_card_escape_comparison_operators(
    monkeypatch: pytest.MonkeyPatch,
    fsm_context: FsmContextFactory,
) -> None:
    """Эталон с `<`/`>` экранируется и в разборе, и в карточке копилки."""
    tricky = "<code>SELECT * FROM t WHERE a > 1 AND b <> 0;</code> разбор"
    round_data = {
        "topic": "SQL-запросы",
        "question": "Как выбрать a > 1?",
        "answer": tricky,
    }

    # Показ эталона в чате.
    sender = FakeMessage()
    state = fsm_context({qa_handler.ROUND_KEY: round_data})

    await qa_handler._send_reference(sender, state, round_data, user_id=42)

    text: str = sender.answers[-1]
    assert "&lt;code&gt;" not in text
    assert "<code>SELECT * FROM t WHERE a &gt; 1 AND b &lt;&gt; 0;</code>" in text

    # Карточка копилки.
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


def test_qa_topics_kb_numbers_topics_and_adds_navigation() -> None:
    """Клавиатура тем: номера переносятся после 8-й кнопки, снизу навигация.

    Это единственное место, где проверяется перенос строк: общий лимит
    ``NUMBER_BUTTONS_PER_ROW`` не должен схлопывать неполный ряд с навигацией.
    """
    markup = qa_topics_kb(10)
    rows = [[button.text for button in row] for row in markup.inline_keyboard]

    assert rows == [
        ["1", "2", "3", "4", "5", "6", "7", "8"],
        ["9", "10"],
        [QaButton.START.text],
        [QaButton.BACK_TO_QA_MENU.text],
    ]
    assert callbacks_of(markup) == {
        *(QaTopicCallback(index=index).pack() for index in range(10)),
        QaCb.START,
        MainCb.IT_QA_KB,
    }


async def test_choose_topic_sends_numbered_list(
    fsm_state: FSMContext,
    event_router: EventRouter,
    stub: Stubber,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список и кнопки-номера."""
    sections = [
        KbSection(title="HTTP-коды", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL <индексы>", content="x" * MIN_CONTENT_LENGTH),
    ]
    stub.value("games.qa.handler.load_kb_sections", lambda: sections)

    pressed = await event_router.callback(qa_router, QaCb.TOPICS, fsm_state)

    state = await fsm_state.get_data()
    # ТОПИКИ сохраняются по порядку: так номер кнопки даёт точную тему.
    assert state[qa_handler.TOPICS_KEY] == ["HTTP-коды", "SQL <индексы>"]
    text = pressed.message.answers[-1]
    assert "1. HTTP-коды" in text
    # Название экранируется: `<` из заголовка не ломает HTML.
    assert "2. SQL &lt;индексы&gt;" in text
    assert callbacks_of(pressed.message.answer_markups[-1]) == callbacks_of(
        qa_topics_kb(len(sections))
    )


async def test_choose_topic_reports_empty_kb(
    fsm_state: FSMContext,
    event_router: EventRouter,
    stub: Stubber,
) -> None:
    """Пустая база знаний — сообщение EMPTY_KB_MESSAGE вместо списка тем."""
    stub.value("games.qa.handler.load_kb_sections", list)

    pressed = await event_router.callback(qa_router, QaCb.TOPICS, fsm_state)

    assert (await fsm_state.get_data()).get(qa_handler.TOPICS_KEY) is None
    assert pressed.message.answers[-1] == qa_handler.EMPTY_KB_MESSAGE


async def test_start_topic_question_uses_chosen_section(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер темы превращается в раздел конспекта и закрепляет тему в FSM."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value("games.qa.handler.load_kb_sections", lambda: sections)
    stub.value("games.qa.handler._ask_question", fake_ask_question)
    state = fsm_context({qa_handler.TOPICS_KEY: ["Теория тестирования", "SQL"]})

    await event_router.callback(qa_router, QaTopicCallback(index=1).pack(), state)

    assert asked == [sections[1]]
    assert (await state.get_data())[qa_handler.PINNED_TOPIC_KEY] == "SQL"


async def test_start_topic_question_rejects_stale_index(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """Номер вне сохранённого списка не запускает вопрос."""
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        *_args: object,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value("games.qa.handler.load_kb_sections", lambda: [])
    stub.value("games.qa.handler._ask_question", fake_ask_question)
    state = fsm_context({qa_handler.TOPICS_KEY: []})

    pressed = await event_router.callback(
        qa_router, QaTopicCallback(index=5).pack(), state
    )

    assert asked == []
    assert "Тема не найдена" in pressed.message.answers[-1]


async def test_next_question_stays_in_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«➡️ Ещё по теме» берёт раздел из закреплённой темы, а не случайный."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value("games.qa.handler.load_kb_sections", lambda: sections)
    stub.value("games.qa.handler._ask_question", fake_ask_question)
    state = fsm_context({qa_handler.PINNED_TOPIC_KEY: "SQL"})

    await event_router.callback(qa_router, QaCb.NEXT, state)

    assert asked == [sections[1]]


async def test_start_round_clears_pinned_topic(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    event_router: EventRouter,
) -> None:
    """«🎲 По всей базе» сбрасывает закреплённую тему и идёт по всей базе."""
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    stub.value("games.qa.handler._ask_question", fake_ask_question)
    state = fsm_context({qa_handler.PINNED_TOPIC_KEY: "SQL"})

    await event_router.callback(qa_router, QaCb.START, state)

    assert (await state.get_data())[qa_handler.PINNED_TOPIC_KEY] is None
    assert asked == [None]


async def test_ask_question_excludes_asked_questions(
    fsm_context: FsmContextFactory,
    stub: Stubber,
    fake_message_type: type[FakeMessage],
) -> None:
    """Раунд передаёт историю прошлых вопросов в exclude_questions."""
    captured: dict[str, list[str]] = {}

    async def fake_generate(
        section: KbSection,
        exclude_questions: list[str] | None = None,
        *,
        temperature: float = 0.9,
    ) -> QaQuestion:
        captured["excluded"] = list(exclude_questions or [])
        return QaQuestion(
            topic="SQL",
            question="Что такое индекс?",
            answer="Структура для ускорения поиска.",
        )

    stub.value("games.qa.handler.generate_qa_question", fake_generate)
    stub.value(
        "games.qa.handler.load_kb_sections",
        lambda: [KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH)],
    )
    state = fsm_context(
        {
            qa_handler.PINNED_TOPIC_KEY: "SQL",
            qa_handler.QUESTIONS_HISTORY_KEY: ["Что такое первичный ключ?"],
        }
    )
    callback = make_callback_query("", FakeMessage())

    await qa_handler._ask_question(callback, state, section=None)

    assert captured["excluded"] == ["Что такое первичный ключ?"]
    data = await state.get_data()
    assert data[qa_handler.QUESTIONS_HISTORY_KEY] == [
        "Что такое первичный ключ?",
        "Что такое индекс?",
    ]
    # В закреплённой теме клавиатура ответа предлагает «➡️ Ещё по теме».
    answered_markup = message_of(callback).answer_markups[-1]
    assert callbacks_of(answered_markup) == {
        QaCb.SHOW_ANSWER,
        QaCb.NEXT,
        QaCb.START,
        MainCb.IT_QA_KB,
    }
