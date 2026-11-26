"""Тесты игры «🐞 QA по базе знаний»: парсер конспекта, модели JSON и клавиатуры."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types
from aiogram.fsm.context import FSMContext

from common_keyboards import MainButton, MainCb, build_menu, it_menu_keyboard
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
    qa_menu_kb,
    qa_rule_kb,
    qa_solving_kb,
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


def test_parse_kb_drops_short_sections() -> None:
    """Раздел короче MIN_CONTENT_LENGTH символов не попадает в список."""
    text = "## Пусто\n\n" + "x" * (MIN_CONTENT_LENGTH - 1) + "\n"
    assert parse_kb(text) == []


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

    async def fake_ask_ai_json(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, object]:
        return {"is_correct": "false", "is_partial": "да", "reply": "Хорошее начало."}

    monkeypatch.setattr(qa_ai, "ask_ai_json", fake_ask_ai_json)

    verdict = await check_qa_answer(
        question="Зачем нужен индекс?",
        reference_answer="Индекс ускоряет чтение.",
        user_answer="Чтобы быстрее искать",
    )

    assert isinstance(verdict, QaVerdict)
    assert verdict.is_correct is False
    assert verdict.is_partial is True
    assert verdict.reply == "Хорошее начало."

    async def fake_both_true_ai(
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.8,
    ) -> dict[str, object]:
        return {"is_correct": True, "is_partial": True, "reply": "Отлично!"}

    monkeypatch.setattr(qa_ai, "ask_ai_json", fake_both_true_ai)
    strict = await check_qa_answer("q", "a", "a")
    # Верный ответ не может быть одновременно частичным.
    assert strict.is_correct is True
    assert strict.is_partial is False


def test_verdict_label_distinguishes_states() -> None:
    """Ярлык вердикта зависит от пары флагов."""
    assert verdict_label(QaVerdict(True, False, "ok")).startswith("✅")
    assert verdict_label(QaVerdict(False, True, "ok")).startswith("🟡")
    assert verdict_label(QaVerdict(False, False, "ok")).startswith("❌")


def _callback_rows(markup: types.InlineKeyboardMarkup) -> list[list[str]]:
    """Достаёт callback_data кнопок клавиатуры по строкам."""
    return [
        [str(button.callback_data) for button in row] for row in markup.inline_keyboard
    ]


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


def test_it_menu_keyboard_opens_qa() -> None:
    """Меню раздела IT-игр ведёт в QA и обратно в главное меню."""
    assert _callback_rows(it_menu_keyboard()) == [
        [MainCb.IT_QA_KB],
        [MainCb.MENU_MAIN],
    ]


def test_qa_keyboards_use_callback_signals() -> None:
    """Клавиатуры игры собраны из QaButton и возврата в раздел IT."""
    assert _callback_rows(qa_menu_kb()) == [
        [QaCb.START, QaCb.TOPICS],
        [QaCb.RULES],
        [MainCb.MENU_IT_GAMES],
    ]
    assert _callback_rows(qa_rule_kb()) == [
        [QaCb.START],
        [MainCb.MENU_IT_GAMES],
    ]
    assert _callback_rows(qa_solving_kb()) == [
        [QaCb.SHOW_ANSWER],
        [QaCb.NEXT],
        [MainCb.MENU_IT_GAMES],
    ]
    assert _callback_rows(qa_finished_kb()) == [
        [QaCb.NEXT],
        [QaCb.TOPICS],
        [MainCb.MENU_IT_GAMES],
    ]


def test_qa_buttons_declare_required_texts() -> None:
    """Все обязательные кнопки раунда объявлены и ведут на свои сигналы."""
    texts = {button.text for button in QaButton}
    assert {
        "📖 Показать эталон",
        "➡️ Следующий вопрос",
        "📚 Выбрать тему",
        "⬅️ К IT-играм",
    } <= texts
    assert QaCb.START != MainCb.IT_QA_KB
    assert MainButton.QA_KB.cb == MainCb.IT_QA_KB
    assert MainButton.IT_GAMES.cb == MainCb.MENU_IT_GAMES


def test_qa_finished_kb_hides_save_button_for_players() -> None:
    """У обычного игрока кнопки копилки нет."""
    assert QaCb.SAVE not in _callback_rows(qa_finished_kb())[0]


def test_qa_finished_kb_shows_save_button_for_admin() -> None:
    """Владельцу доступна кнопка «💾 В копилку», после отправки — «✅ Сохранено»."""
    assert _callback_rows(qa_finished_kb(can_save=True)) == [
        [QaCb.SAVE],
        [QaCb.NEXT],
        [QaCb.TOPICS],
        [MainCb.MENU_IT_GAMES],
    ]
    saved_markup = qa_finished_kb(can_save=True, saved=True)
    assert _callback_rows(saved_markup)[0] == [QaCb.SAVE]
    assert saved_markup.inline_keyboard[0][0].text == QaButton.SAVED.text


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
    assert saved_markup.inline_keyboard[0][0].text == QaButton.SAVED.text
    callback.answer.assert_awaited_once_with("Сохранено в канал ✅")


def test_main_menu_has_it_section() -> None:
    """Новый раздел доступен из главного меню отдельной кнопкой."""
    assert MainCb.MENU_IT_GAMES in _callback_rows(build_menu(MainButton.IT_GAMES))[0]


def test_qa_topics_kb_numbers_topics_and_adds_navigation() -> None:
    """Клавиатура тем: кнопки 1..total, затем экран игры и раздел IT-игр."""
    rows = _callback_rows(qa_topics_kb(7))

    assert rows[:2] == [
        [QaTopicCallback(index=index).pack() for index in range(5)],
        [QaTopicCallback(index=5).pack(), QaTopicCallback(index=6).pack()],
    ]
    assert rows[-2:] == [[MainCb.IT_QA_KB], [MainCb.MENU_IT_GAMES]]
    unpacked = QaTopicCallback.unpack(rows[0][0])
    assert unpacked.index == 0
    # Единица на кнопке соответствует индексу 0 в списке тем.
    assert qa_topics_kb(1).inline_keyboard[0][0].text == "1"


def _make_topic_callback(index: int = 0) -> MagicMock:
    """Мок нажатия кнопки-номера темы с готовым ответом бота в чат."""
    callback = MagicMock(spec=types.CallbackQuery)
    callback.answer = AsyncMock()
    callback.message = MagicMock(spec=types.Message)
    callback.message.answer = AsyncMock()
    return callback


def test_qa_topics_callback_roundtrip() -> None:
    """QaTopicCallback упаковывает и распаковывает номер темы."""
    packed = QaTopicCallback(index=3).pack()
    assert packed.startswith("qa_topic:")
    assert QaTopicCallback.unpack(packed).index == 3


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
    """Номер темы превращается в конкретный раздел конспекта."""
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
    state = AsyncMock()
    state.get_data.return_value = {
        qa_handler.TOPICS_KEY: ["Теория тестирования", "SQL"]
    }

    await qa_handler.start_topic_question(callback, QaTopicCallback(index=1), state)

    callback.answer.assert_awaited_once_with()
    assert asked == [sections[1]]


async def test_start_topic_question_rejects_stale_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер вне сохранённого списка не запускает вопрос."""
    monkeypatch.setattr(qa_handler, "load_kb_sections", lambda: [])
    asked: list[KbSection | None] = []

    async def fake_ask_question(
        callback: types.CallbackQuery,
        state: FSMContext,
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
