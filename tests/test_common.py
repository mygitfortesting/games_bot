"""Тесты общих хелперов ``games/common.py``."""

import pytest

from games.common import (
    is_admin,
    numbered_topics_text,
    safe_html_with_code,
    save_card_body,
    save_chat_id,
)

# Корректная разметка: парные теги остаются настоящими, спецсимволы экранируются.
VALID_MARKUP: list[tuple[str, str]] = [
    pytest.param(
        "SELECT * FROM users WHERE age > 18 AND id <> 0",
        "SELECT * FROM users WHERE age &gt; 18 AND id &lt;&gt; 0",
        id="plain-comparisons",
    ),
    pytest.param(
        "<code>SELECT 1 WHERE a > 2;</code>",
        "<code>SELECT 1 WHERE a &gt; 2;</code>",
        id="paired-code",
    ),
    pytest.param(
        "a < b <code>x > y</code> c < d",
        "a &lt; b <code>x &gt; y</code> c &lt; d",
        id="code-among-prose",
    ),
    pytest.param(
        "<code>SELECT `abc` FROM t</code>",
        "<code>SELECT `abc` FROM t</code>",
        id="inline-quotes-inside-code",
    ),
    pytest.param(
        "<code>x</code> и `json_object`",
        "<code>x</code> и <code>json_object</code>",
        id="inline-quotes-in-prose",
    ),
    pytest.param(
        "<b>Проблема:</b> амперсанд &",
        "<b>Проблема:</b> амперсанд &amp;",
        id="paired-bold",
    ),
    pytest.param(
        "Код `<b>x</b>` и формула `a < b`",
        "Код <code>&lt;b&gt;x&lt;/b&gt;</code> и формула <code>a &lt; b</code>",
        id="markup-inside-inline-quotes",
    ),
    pytest.param(
        "<b>Заголовок</b> <code>print('<b>')</code>",
        "<b>Заголовок</b> <code>print('&lt;b&gt;')</code>",
        id="bold-inside-listing",
    ),
    pytest.param(
        "<strong>Итог:</strong> поле `user_id` до пары, а дальше `<strong>` в",
        "<b>Итог:</b> поле <code>user_id</code> до пары, а дальше `<strong>` в",
        id="strong-and-inline",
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
        "<code>QL `a`</code>",
        "<code>QL `a`</code>",
        id="inline-quotes-inside-listing",
    ),
]

# Непарные теги ``<code>``: открывающий исчезает, закрывающий остаётся текстом.
UNPAIRED_CODE_MARKUP: list[tuple[str, str]] = [
    pytest.param("<code>SELECT 1", "SELECT 1", id="open"),
    pytest.param("SELECT 1</code>", "SELECT 1&lt;/code&gt;", id="close"),
    pytest.param("<code>a < b", "a &lt; b", id="open-with-comparison"),
]

# Сломанная и опасная разметка: чужие теги не оживают, одиночные — тоже.
BROKEN_MARKUP: list[tuple[str, str]] = [
    pytest.param(
        "<script>alert(1)</script> и <span>блок</span>",
        "&lt;script&gt;alert(1)&lt;/script&gt; и &lt;span&gt;блок&lt;/span&gt;",
        id="unknown-tags",
    ),
    pytest.param("<b>жирный", "&lt;b&gt;жирный", id="unpaired-bold"),
    pytest.param(
        "<strong>x</strong> и <b>y",
        "<b>x</b> и &lt;b&gt;y",
        id="paired-strong-and-unpaired-bold",
    ),
]

# Блочные HTML-теги модели превращаются в переносы строк, а не в видимый текст.
BLOCK_TAGS: list[tuple[str, str]] = [
    pytest.param("<p>Текст</p><p>Второй</p>", "Текст\n\nВторой", id="p"),
    pytest.param("Первая<br>Вторая", "Первая\nВторая", id="br"),
    pytest.param("Первая<BR />Вторая", "Первая\nВторая", id="br-upper"),
    pytest.param("Первая<br/>Вторая", "Первая\nВторая", id="br-slash"),
    pytest.param("<div>Один</div><div>Два</div>", "Один\n\nДва", id="div"),
    pytest.param(
        "<p>Сравнение a < b</p><p>Второй<br>абзац id <> 0</p>",
        "Сравнение a &lt; b\n\nВторой\nабзац id &lt;&gt; 0",
        id="paragraphs-and-sql",
    ),
    pytest.param("<p>a</p>\n\n\n\n<p>b</p>", "a\n\nb", id="collapsed-blank-lines"),
    pytest.param(
        "<code>x <b> y</code> a < b",
        "<code>x &lt;b&gt; y</code> a &lt; b",
        id="block-tag-inside-code",
    ),
]


@pytest.mark.parametrize(("source", "expected"), VALID_MARKUP)
def test_safe_html_with_code_formats_valid_markup(source: str, expected: str) -> None:
    """Парные теги остаются разметкой, спецсимволы и инлайн-код обрабатываются."""
    assert safe_html_with_code(source) == expected


@pytest.mark.parametrize(("source", "expected"), BROKEN_MARKUP)
def test_safe_html_with_code_sanitizes_broken_tags(
    source: str,
    expected: str,
) -> None:
    """Чужие и непарные жирные теги экранируются: разметка не ломается."""
    assert safe_html_with_code(source) == expected


@pytest.mark.parametrize(("source", "expected"), UNPAIRED_CODE_MARKUP)
def test_safe_html_with_code_handles_unpaired_code_tag(
    source: str,
    expected: str,
) -> None:
    """Непарный ``<code>`` удаляется, непарный ``</code>`` виден текстом."""
    rendered = safe_html_with_code(source)

    assert rendered == expected
    assert rendered.count("<code>") == rendered.count("</code>")


@pytest.mark.parametrize(("source", "expected"), BLOCK_TAGS)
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
