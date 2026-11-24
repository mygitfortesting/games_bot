"""Тесты игры «🐞 QA по базе знаний»: парсер конспекта, модели JSON и клавиатуры."""

from pathlib import Path

import pytest
from aiogram import types

from common_keyboards import MainButton, MainCb, build_menu, it_menu_keyboard
from games.qa import ai as qa_ai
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
    qa_finished_kb,
    qa_menu_kb,
    qa_rule_kb,
    qa_solving_kb,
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


def test_it_menu_keyboard_opens_qa() -> None:
    """Меню раздела IT-игр ведёт в QA и обратно в главное меню."""
    assert _callback_rows(it_menu_keyboard()) == [
        [MainCb.IT_QA_KB],
        [MainCb.MENU_MAIN],
    ]


def test_qa_keyboards_use_callback_signals() -> None:
    """Клавиатуры игры собраны из QaButton и возврата в раздел IT."""
    assert _callback_rows(qa_menu_kb()) == [
        [QaCb.START, QaCb.RULES],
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
        [MainCb.MENU_IT_GAMES],
    ]


def test_qa_buttons_declare_required_texts() -> None:
    """Все обязательные кнопки раунда объявлены и ведут на свои сигналы."""
    texts = {button.text for button in QaButton}
    assert {"📖 Показать эталон", "➡️ Следующий вопрос", "⬅️ К IT-играм"} <= texts
    assert QaCb.START == MainCb.IT_QA_KB
    assert MainButton.QA_KB.cb == MainCb.IT_QA_KB
    assert MainButton.IT_GAMES.cb == MainCb.MENU_IT_GAMES


def test_main_menu_has_it_section() -> None:
    """Новый раздел доступен из главного меню отдельной кнопкой."""
    assert MainCb.MENU_IT_GAMES in _callback_rows(build_menu(MainButton.IT_GAMES))[0]
