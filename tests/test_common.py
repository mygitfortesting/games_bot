"""Тесты общего хелпера ``safe_html_with_code`` из ``games/common.py``."""

from games.common import safe_html_with_code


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
