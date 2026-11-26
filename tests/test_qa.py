"""Тесты игры «🐞 QA по базе знаний»: парсер конспекта, модели JSON и клавиатуры."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types
from aiogram.fsm.context import FSMContext
from conftest import callbacks_of, texts_of

from common_keyboards import MainButton, MainCb
from games.qa import ai as qa_ai
from games.qa import handler as qa_handler
from games.qa.ai import (
    QaQuestion,
    QaVerdict,
    check_qa_answer,
    generate_qa_question,
    verdict_label,
)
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ LLM превращается в QaQuestion с темой, вопросом и эталоном."""
    captured: dict[str, str] = {}

    async def fake_ask_ai_json(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, str]:
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return {
            "topic": "Идемпотентность",
            "question": "Что произойдёт при повторном DELETE?",
            "answer": "Состояние сервера не изменится.",
            "_model": "primary/test-model",
        }

    monkeypatch.setattr(qa_ai, "ask_ai_json", fake_ask_ai_json)
    monkeypatch.setattr(qa_ai, "pick_seed_word", lambda: "мост")

    section = KbSection(title="HTTP-методы", content="DELETE идемпотентен.")
    question = await generate_qa_question(section, exclude_questions=["старый вопрос"])

    assert isinstance(question, QaQuestion)
    assert question.topic == "Идемпотентность"
    assert question.question.startswith("Что произойдёт")
    assert question.answer
    assert question.model_name == "primary/test-model"
    assert "HTTP-методы" in captured["user"]
    assert "«мост»" in captured["user"]
    assert "СТРОГИЙ ЗАПРЕТ" in captured["user"]


async def test_check_qa_answer_parses_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Флаги вердикта разбираются общим parse_bool, частичный — не верный."""
    monkeypatch.setattr(
        qa_ai,
        "ask_ai_json",
        AsyncMock(
            return_value={
                "is_correct": "false",
                "is_partial": "да",
                "reply": "Хорошее начало.",
            }
        ),
    )

    verdict = await check_qa_answer(
        question="Зачем нужен индекс?",
        reference_answer="Индекс ускоряет чтение.",
        user_answer="Чтобы быстрее искать",
    )

    assert isinstance(verdict, QaVerdict)
    assert verdict.is_correct is False
    assert verdict.is_partial is True
    assert verdict.reply == "Хорошее начало."

    monkeypatch.setattr(
        qa_ai,
        "ask_ai_json",
        AsyncMock(
            return_value={
                "is_correct": True,
                "is_partial": True,
                "reply": "Отлично!",
            }
        ),
    )

    strict = await check_qa_answer("q", "a", "a")
    # Верный ответ не может быть одновременно частичным.
    assert strict.is_correct is True
    assert strict.is_partial is False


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
        QaButton.ALL_BASE.text,
        QaButton.TOPICS.text,
        MainButton.BACK_TO_IT.text,
    } <= {button.text for button in QaButton} | {button.text for button in MainButton}
    # «🎲 По всей базе» появляется в раунде с другой подписью, но с тем же сигналом.
    assert QaButton.START.cb == QaButton.ALL_BASE.cb == QaCb.START
    # Открытие игры из меню и старт раунда — разные сигналы.
    assert MainButton.BACK_TO_IT.cb == MainCb.MENU_IT_GAMES


def test_qa_finished_kb_hides_save_button_for_players() -> None:
    """У обычного игрока кнопки копилки нет, навигация сохранена."""
    callbacks = callbacks_of(qa_finished_kb())

    assert QaCb.SAVE not in callbacks
    assert {QaCb.START, QaCb.TOPICS, MainCb.MENU_IT_GAMES} <= callbacks


def test_qa_finished_kb_shows_save_button_for_admin() -> None:
    """Владельцу доступна копилка, а в закреплённой теме — «➡️ Ещё по теме»."""
    admin_markup = qa_finished_kb(can_save=True)
    assert callbacks_of(admin_markup) == {
        QaCb.SAVE,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.MENU_IT_GAMES,
    }
    assert QaButton.SAVE.text in texts_of(admin_markup)

    # «🎲 По всей базе» при закреплённой теме превращается в «➡️ Ещё по теме».
    in_topic_callbacks = callbacks_of(qa_finished_kb(can_save=True, in_topic=True))
    assert in_topic_callbacks == {
        QaCb.SAVE,
        QaCb.NEXT,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.MENU_IT_GAMES,
    }
    # Повторно отправленный вопрос помечает кнопку как «✅ Сохранено».
    saved_markup = qa_finished_kb(can_save=True, saved=True)
    assert callbacks_of(saved_markup) == callbacks_of(admin_markup)
    assert {QaButton.SAVED.text, QaButton.NEXT_IN_TOPIC.text} & texts_of(
        saved_markup
    ) == {QaButton.SAVED.text}
    # У игрока без темы — та же навигация, только без копилки и «Ещё по теме».
    assert callbacks_of(qa_finished_kb(in_topic=True)) == {
        QaCb.NEXT,
        QaCb.START,
        QaCb.TOPICS,
        MainCb.MENU_IT_GAMES,
    }


async def test_save_qa_card_forbidden_for_player(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Не владелец молча игнорируется, карточка в канал не уходит."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")
    callback = _make_save_callback(user_id=42)
    state = AsyncMock()

    await qa_handler.save_qa_card(callback, state)

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with()


async def test_save_qa_card_without_chat_alerts_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без QA_SAVE_CHAT_ID и LOG_CHAT_ID владельцу сообщают, что канала нет."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.delenv("QA_SAVE_CHAT_ID", raising=False)
    monkeypatch.delenv("LOG_CHAT_ID", raising=False)
    callback = _make_save_callback(user_id=777)

    await qa_handler.save_qa_card(callback, AsyncMock())

    callback.bot.send_message.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        qa_handler.NO_SAVE_CHAT_TEXT, show_alert=True
    )


async def test_save_qa_card_sends_html_card_to_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Владелец отправляет карточку с темой, вопросом, эталоном и разбором ИИ."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = AsyncMock()
    state.get_data.return_value = {
        qa_handler.ROUND_KEY: ROUND_DATA,
        qa_handler.REVIEW_KEY: "Не хватило термина «идемпотентность».",
    }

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
    assert QaButton.SAVED.text in texts_of(saved_markup)
    assert QaButton.SAVE.text not in texts_of(saved_markup)
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


async def test_qa_reference_and_card_escape_comparison_operators(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Эталон с `<`/`>` экранируется и в разборе, и в карточке копилки."""
    tricky = "<code>SELECT * FROM t WHERE a > 1 AND b <> 0;</code> разбор"
    round_data = {
        "topic": "SQL-запросы",
        "question": "Как выбрать a > 1?",
        "answer": tricky,
    }

    # Показ эталона в чате.
    message = MagicMock(spec=types.Message)
    message.answer = AsyncMock()
    state = AsyncMock()
    state.get_data.return_value = {qa_handler.ROUND_KEY: round_data}

    await qa_handler._send_reference(message, state, round_data, user_id=42)

    text: str = message.answer.await_args.args[0]
    assert "&lt;code&gt;" not in text
    assert "<code>SELECT * FROM t WHERE a &gt; 1 AND b &lt;&gt; 0;</code>" in text

    # Карточка копилки.
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    callback = _make_save_callback(user_id=777)
    state = AsyncMock()
    state.get_data.return_value = {
        qa_handler.ROUND_KEY: round_data,
        qa_handler.REVIEW_KEY: "a < b указано неверно",
    }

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
        [QaButton.ALL_BASE.text],
        [MainButton.BACK_TO_IT.text],
    ]
    assert callbacks_of(markup) == {
        *(QaTopicCallback(index=index).pack() for index in range(10)),
        QaCb.START,
        MainCb.MENU_IT_GAMES,
    }


def _make_topic_callback(index: int = 0) -> MagicMock:
    """Мок нажатия кнопки-номера темы с готовым ответом бота в чат."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.answer = AsyncMock()
    return callback


async def test_choose_topic_sends_numbered_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«📚 Выбрать тему» показывает нумерованный список и кнопки-номера."""
    sections = [
        KbSection(title="HTTP-коды", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL <индексы>", content="x" * MIN_CONTENT_LENGTH),
    ]
    monkeypatch.setattr(qa_handler, "load_kb_sections", lambda: sections)
    callback = _make_topic_callback()
    state = AsyncMock()
    state.get_data.return_value = {}

    await qa_handler.choose_topic(callback, state)

    callback.answer.assert_awaited_once_with()
    state.update_data.assert_awaited_once_with(
        {qa_handler.TOPICS_KEY: ["HTTP-коды", "SQL <индексы>"]}
    )
    state.clear.assert_not_awaited()
    kwargs = callback.message.answer.await_args.kwargs
    text: str = callback.message.answer.await_args.args[0]
    assert "1. HTTP-коды" in text
    # Название экранируется: `<` из заголовка не ломает HTML.
    assert "2. SQL &lt;индексы&gt;" in text
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["reply_markup"] == qa_topics_kb(len(sections))


async def test_choose_topic_reports_empty_kb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пустая база знаний — сообщение EMPTY_KB_MESSAGE вместо списка тем."""
    monkeypatch.setattr(qa_handler, "load_kb_sections", list)
    callback = _make_topic_callback()
    state = AsyncMock()

    await qa_handler.choose_topic(callback, state)

    state.update_data.assert_not_awaited()
    text: str = callback.message.answer.await_args.args[0]
    assert text == qa_handler.EMPTY_KB_MESSAGE


async def test_start_topic_question_uses_chosen_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер темы превращается в раздел конспекта и закрепляет тему в FSM."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    monkeypatch.setattr(qa_handler, "load_kb_sections", lambda: sections)
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    monkeypatch.setattr(qa_handler, "_ask_question", fake_ask_question)
    callback = _make_topic_callback()
    data: dict[str, object] = {qa_handler.TOPICS_KEY: ["Теория тестирования", "SQL"]}
    state = _make_state(data)

    await qa_handler.start_topic_question(callback, QaTopicCallback(index=1), state)

    callback.answer.assert_awaited_once_with()
    assert asked == [sections[1]]
    assert data[qa_handler.PINNED_TOPIC_KEY] == "SQL"


async def test_start_topic_question_rejects_stale_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер вне сохранённого списка не запускает вопрос."""
    monkeypatch.setattr(qa_handler, "load_kb_sections", lambda: [])
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        *_args: object,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    monkeypatch.setattr(qa_handler, "_ask_question", fake_ask_question)
    callback = _make_topic_callback()
    state = AsyncMock()
    state.get_data.return_value = {qa_handler.TOPICS_KEY: []}

    await qa_handler.start_topic_question(callback, QaTopicCallback(index=5), state)

    assert asked == []
    callback.message.answer.assert_awaited_once()


def _make_state(data: dict[str, object]) -> AsyncMock:
    """Мок FSMContext: чтение данных из словаря, запись — в тот же словарь."""
    state = AsyncMock()
    state.get_data.return_value = data

    async def fake_update_data(values: dict[str, object]) -> None:
        data.update(values)

    state.update_data.side_effect = fake_update_data
    return state


async def test_next_question_stays_in_pinned_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«➡️ Ещё по теме» берёт раздел из закреплённой темы, а не случайный."""
    sections = [
        KbSection(title="Теория тестирования", content="x" * MIN_CONTENT_LENGTH),
        KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH),
    ]
    monkeypatch.setattr(qa_handler, "load_kb_sections", lambda: sections)
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    monkeypatch.setattr(qa_handler, "_ask_question", fake_ask_question)
    state = _make_state({qa_handler.PINNED_TOPIC_KEY: "SQL"})

    await qa_handler.next_qa_question(_make_topic_callback(), state)

    assert asked == [sections[1]]


async def test_start_round_clears_pinned_topic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«🎲 По всей базе» сбрасывает закреплённую тему и идёт по всей базе."""
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
        section: KbSection | None = None,
    ) -> None:
        asked.append(section)

    monkeypatch.setattr(qa_handler, "_ask_question", fake_ask_question)
    data: dict[str, object] = {qa_handler.PINNED_TOPIC_KEY: "SQL"}
    state = _make_state(data)

    await qa_handler.start_qa(_make_topic_callback(), state)

    assert data[qa_handler.PINNED_TOPIC_KEY] is None
    assert asked == [None]


async def test_ask_question_excludes_asked_questions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Раунд передаёт историю прошлых вопросов в exclude_questions."""
    monkeypatch.setattr(
        qa_handler,
        "load_kb_sections",
        lambda: [KbSection(title="SQL", content="x" * MIN_CONTENT_LENGTH)],
    )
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

    monkeypatch.setattr(qa_handler, "generate_qa_question", fake_generate)
    callback = _make_topic_callback()
    status_message = MagicMock(spec=types.Message)
    status_message.delete = AsyncMock()
    callback.message.answer.return_value = status_message
    data: dict[str, object] = {
        qa_handler.PINNED_TOPIC_KEY: "SQL",
        qa_handler.QUESTIONS_HISTORY_KEY: ["Что такое первичный ключ?"],
    }
    state = _make_state(data)

    await qa_handler._ask_question(callback, state, section=None)

    assert captured["excluded"] == ["Что такое первичный ключ?"]
    assert data[qa_handler.QUESTIONS_HISTORY_KEY] == [
        "Что такое первичный ключ?",
        "Что такое индекс?",
    ]
    # В закреплённой теме клавиатура ответа предлагает «➡️ Ещё по теме».
    answered_markup = callback.message.answer.await_args.kwargs["reply_markup"]
    assert callbacks_of(answered_markup) == {
        QaCb.SHOW_ANSWER,
        QaCb.NEXT,
        QaCb.START,
        MainCb.MENU_IT_GAMES,
    }
