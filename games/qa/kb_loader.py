"""Парсер базы знаний QA из Markdown-файла ``data/qa_kb.md``.

Только стандартная библиотека: ``pathlib`` и ``re``. Файл — учебный конспект с
нумерованными заголовками (``1. # Раздел``, ``  2. ## Тема``, ``1. ### Вопрос``),
оглавлением из ссылок и кодом в ```-блоках. Здесь из него получаем плоский
список разделов :class:`KbSection`, по которым игра генерирует вопросы.
"""

import re
from dataclasses import dataclass
from pathlib import Path

# Путь к базе знаний по умолчанию: лежит рядом с пакетом, в корне проекта.
KB_PATH = Path(__file__).resolve().parents[2] / "data" / "qa_kb.md"

# Заголовок Markdown: до трёх решёток вглубь, допускается числовая нумерация.
HEADING_RE = re.compile(r"^\s*(?:\d+\.\s*)?(#{1,3})\s*(?P<title>.+?)\s*#*\s*$")

# Строка оглавления: пункт списка, внутри которого Markdown-ссылка.
TOC_LINK_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s*\[[^\]]+\]\([^)]+\)")

# Блок кода в тройных кавычках (может быть с языковой пометкой).
CODE_FENCE = "```"

# Служебные подзаголовки без содержимого: «#», «### **» и т.п.
EMPTY_TITLE_RE = re.compile(r"^[\s*_#\-:]+$")

# Блоки короче этой длины пропускаем: из одного заголовка вопрос не сделать.
MIN_CONTENT_LENGTH = 50

# Если разделов не набралось, игра говорит игроку это сообщение.
EMPTY_KB_MESSAGE = (
    "📭 База знаний пуста или не найдена. "
    "Проверь файл <code>data/qa_kb.md</code> и попробуй снова."
)


@dataclass(frozen=True)
class KbSection:
    """Один раздел базы знаний: заголовок и текст под ним."""

    title: str
    content: str


def _clean_title(raw: str) -> str:
    """Убирает Markdown-разметку из заголовка и разворачивает экранирование."""
    title = raw.replace("\\", "").replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", title).strip()


def _is_content_line(line: str) -> bool:
    """Строка может попасть в содержание раздела (не пустая и не заголовок)."""
    stripped = line.strip()
    return bool(stripped) and stripped != CODE_FENCE


def parse_kb(text: str) -> list[KbSection]:
    """Разбивает исходный Markdown базы знаний на разделы ``#``/``##``/``###``.

    Логика простая и предсказуемая:

    1. Строки внутри ```-блоков кода не считаются заголовками (там есть ``#``
       в комментариях, например в SQL).
    2. Пункты оглавления со ссылками ``[текст](#anchor)`` — не заголовки, их пропускаем.
    3. Заголовок без текста (``###``, ``## **``) закрывает предыдущий блок, но новый
       не открывает — иначе пустые блоки вытеснили бы живые разделы.
    4. Блок с содержанием короче :data:`MIN_CONTENT_LENGTH` символов отбрасываем.

    Возвращает список разделов в порядке следования в документе.
    """
    sections: list[KbSection] = []
    title: str | None = None
    buffer: list[str] = []
    in_code = False

    def flush() -> None:
        """Сохраняет накопленный блок, если в нём достаточно содержания."""
        if title is None:
            return
        content = "\n".join(line for line in buffer if line.strip()).strip()
        if len(content) >= MIN_CONTENT_LENGTH:
            sections.append(KbSection(title=title, content=content))

    for line in text.splitlines():
        if line.strip().startswith(CODE_FENCE):
            in_code = not in_code
        if not in_code:
            heading = HEADING_RE.match(line)
            if heading is not None:
                flush()
                title, buffer = None, []
                candidate = _clean_title(heading.group("title"))
                if candidate and not EMPTY_TITLE_RE.match(candidate):
                    title = candidate
                continue
            if title is not None and TOC_LINK_RE.match(line):
                continue
        if title is not None and _is_content_line(line):
            buffer.append(line)

    flush()
    return sections


def load_kb_sections(path: Path | None = None) -> list[KbSection]:
    """Читает ``data/qa_kb.md`` и возвращает его разделы.

    Безопасный фолбэк: если файла нет, он не читается или разделов не нашлось,
    возвращается пустой список — хендлер покажет игроку :data:`EMPTY_KB_MESSAGE`.
    """
    kb_path = path or KB_PATH
    try:
        raw = kb_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    return parse_kb(raw)
