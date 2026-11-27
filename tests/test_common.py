"""Тесты общих хелперов ``games/common.py``."""

import pytest

from games.common import (
    is_admin,
    numbered_topics_text,
    safe_html_with_code,
    save_card_body,
    save_chat_id,
)


def test_safe_html_with_code_escapes_comparison_operators() -> None:
    """Символы `<` и `>` вне тегов кода экранируются."""
    text = safe_html_with_code("SELECT * FROM users WHERE age > 18 AND id <> 0")

    assert text == "SELECT * FROM users WHERE age &gt; 18 AND id &lt;&gt; 0"


def test_safe_html_with_code_keeps_paired_code_tags() -> None:
    """Парные ``<code>``/``</code>`` возвращаются как настоящие теги."""
    text = safe_html_with_code("<code>SELECT 1 WHERE a > 2;</code>")

    assert text == "<code>SELECT 1 WHERE a &gt; 2;</code>"


def test_safe_html_with_code_escapes_other_tags() -> None:
    """Другие теги модели не превращаются в разметку Telegram."""
    text = safe_html_with_code("<b>жирный</b> и амперсанд &")

    assert text == "&lt;b&gt;жирный&lt;/b&gt; и амперсанд &amp;"


def test_safe_html_with_code_escapes_unbalanced_code_tag() -> None:
    """Одиночный тег не восстанавливается, если пары нет: разметка не сломается."""
    assert safe_html_with_code("<code>SELECT 1") == "&lt;code&gt;SELECT 1"
    assert safe_html_with_code("SELECT 1</code>") == "SELECT 1&lt;/code&gt;"


def test_safe_html_with_code_restores_only_paired_tags() -> None:
    """При одной паре <code> восстанавливается только она."""
    text = safe_html_with_code("a < b <code>x > y</code> c < d")

    assert text == "a &lt; b <code>x &gt; y</code> c &lt; d"


def test_save_card_body_puts_tag_first_and_review_last() -> None:
    """Карточка копилки: тег в первой строке, разбор ИИ — в конце и экранирован."""
    card = save_card_body(
        "#sql_база",
        ["🗄 <b>Тема:</b> JOIN", "", "📖 <b>Эталон:</b>", "a > b"],
        "в ответе a < b",
    )

    assert card.startswith("#sql_база\n")
    assert card.endswith("Разбор ответа ИИ:</b>\nв ответе a &lt; b")
    # Строки карточки игра уже экранировала сама.
    assert "a > b" in card


def test_save_card_body_without_review_has_no_review_block() -> None:
    """Пустой разбор не добавляет блок «Разбор ответа ИИ»."""
    card = save_card_body("#qa_база", ["🍇 вопрос"])

    assert card == "#qa_база\n🍇 вопрос"


def test_numbered_topics_text_escapes_titles() -> None:
    """Список тем нумеруется с 1 и экранирует заголовки (по умолчанию html.escape)."""
    text = numbered_topics_text("📚 <b>Темы</b>", ["SQL <индексы>", "NULL"])

    assert text.startswith("📚 <b>Темы</b>\n\n")
    assert "1. SQL &lt;индексы&gt;" in text
    assert "2. NULL" in text


def test_is_admin_and_save_chat_id_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Владелец определяется по ADMIN_ID, канал копилки — из отдельной переменной."""
    monkeypatch.setenv("ADMIN_ID", "777")
    monkeypatch.setenv("QA_SAVE_CHAT_ID", "-100777")
    monkeypatch.setenv("LOG_CHAT_ID", "-100500")

    assert is_admin(777) is True
    assert is_admin(42) is False
    assert is_admin(None) is False
    assert save_chat_id() == "-100777"

    monkeypatch.delenv("QA_SAVE_CHAT_ID")
    assert save_chat_id() == "-100500"

    monkeypatch.setenv("ADMIN_ID", "")
    assert is_admin(0) is False
