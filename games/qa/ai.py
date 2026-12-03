"""Модели и генерация/проверка вопросов игры «🐞 QA по базе знаний»."""

from dataclasses import dataclass

from games.common import ItLevel, build_level_hint
from games.qa.kb_loader import KbSection
from services.ai_client import (
    ask_ai_json,
    build_exclusion_hint,
    parse_bool,
    pick_seed_word,
    user_pick_prompt,
)


@dataclass(frozen=True)
class QaQuestion:
    """Один вопрос раунда: тема из базы знаний, вопрос и эталонный разбор."""

    topic: str
    question: str
    answer: str
    model_name: str = ""


@dataclass(frozen=True)
class QaVerdict:
    """Вердикт проверки ответа игрока: верно / частично / неверно."""

    is_correct: bool
    is_partial: bool
    reply: str
    model_name: str = ""


SYSTEM_QA_GEN_PROMPT = """
Ты — опытный QA-инженер, который проводит техническое собеседование.
Тебе дают фрагмент учебной базы знаний по тестированию. Придумай по нему ОДИН вопрос.
Сложность вопроса строго соответствует уровню, указанному в задании: для Junior
не спрашивай о тонкостях более высокого уровня.

Требования к вопросу:
1. Формат — либо каверзный вопрос с собеседования, либо практический кейс из реальной работы («Что произойдёт, если...», «Как бы ты проверил...», «Почему...»).
2. Используй фрагмент как основу для темы и контекста вопроса, но проверяй техническую достоверность фактов с позиции актуальной практики тестирования.
3. Вопрос не должен быть вопросом на заучивание определений: проверяй понимание, умение применить знание и увидеть нюанс.
4. Решается за 1–3 минуты размышления, без вычислений и без узкой зубрёжки.
5. "topic" — короткое название темы (3–8 слов) из заголовка фрагмента.
6. "question" — текст вопроса (1–3 предложения), без подсказок и без ответа внутри.
7. "answer" — объективно верный эталонный разбор ответа уровня, указанного в задании (3–6 предложений, с ключевыми терминами). Если во фрагменте конспекта допущена фактическая ошибка или устаревшая информация — в эталоне напиши правильный вариант и в конце добавь строку: «⚠️ В конспекте неточность: [в чём ошибка]».
8. Язык: строго русский.

Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "topic": "Название темы",
  "question": "Текст вопроса",
  "answer": "Эталонный разбор ответа"
}
""".strip()


SYSTEM_QA_CHECK_PROMPT = """
Ты — доброжелательный, но требовательный опытный QA-инженер на техническом интервью.
Оцени ответ игрока на вопрос по базе знаний строго по уровню, указанному в задании.

Правила оценки:
1. is_correct = true, если игрок верно передал ключевую суть эталонного ответа (своими словами, с синонимами и мелкими опечатками — это нормально).
2. is_partial = true, если игрок ухватил часть верных мыслей, но пропустил важный нюанс или ключевой термин. При is_partial=true is_correct=false.
3. is_correct = false и is_partial = false, если ответ неверный или не по теме.
4. reply — обратная связь по-русски, 2–4 предложения:
   - сначала похвали за точные мысли игрока (если они есть), конкретно, без воды;
   - затем коротко скажи, чего не хватило до уровня, указанного в задании, и назови нужные термины;
   - не пересказывай эталонный ответ целиком — только недостающие акценты;
   - тон уважительный, без снисходительности и без канцелярита.

Язык: строго русский.
Верни ответ СТРОГО в формате JSON без markdown-обёрток:
{
  "is_correct": false,
  "is_partial": false,
  "reply": "Обратная связь игроку"
}
""".strip()


async def generate_qa_question(
    section: KbSection,
    exclude_questions: list[str] | None = None,
    *,
    temperature: float = 0.9,
    level: ItLevel = ItLevel.MIDDLE,
) -> QaQuestion:
    """Генерирует один вопрос по выбранному разделу базы знаний.

    ``section`` — тема и текст фрагмента конспекта; ``exclude_questions`` — уже
    заданные вопросы, их и близкие формулировки модель повторять не должна;
    ``level`` — уровень сложности вопроса и эталонного разбора.
    """
    instruction = (
        "Придумай один каверзный вопрос с собеседования или практический кейс "
        f"по теме «{section.title}».\n\n"
        f"{build_level_hint(level)}\n\n"
        f"Материал базы знаний:\n{section.content}"
    )
    user_prompt = user_pick_prompt(instruction, pick_seed_word())
    user_prompt += build_exclusion_hint(exclude_questions or [])

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_QA_GEN_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            return QaQuestion(
                topic=str(data["topic"]),
                question=str(data["question"]),
                answer=str(data["answer"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для вопроса QA-игры")


async def check_qa_answer(
    question: str,
    reference_answer: str,
    user_answer: str,
    *,
    temperature: float = 0.2,
    level: ItLevel = ItLevel.MIDDLE,
) -> QaVerdict:
    """Оценивает ответ игрока по эталонному разбору (верно / частично / неверно).

    ``level`` — уровень сложности: обратная связь адресована кандидату этого
    уровня, требования к ответу ему соответствуют.
    """
    user_prompt = (
        f"Вопрос: {question}\n"
        f"Эталонный разбор: {reference_answer}\n"
        f"Ответ игрока: «{user_answer}»\n\n"
        f"{build_level_hint(level)}\n\n"
        f"Оцени ответ игрока строго по инструкции."
    )

    for attempt in range(2):
        data = await ask_ai_json(
            SYSTEM_QA_CHECK_PROMPT,
            user_prompt,
            temperature=temperature,
        )
        try:
            is_correct = parse_bool(data.get("is_correct"))
            is_partial = parse_bool(data.get("is_partial")) and not is_correct
            return QaVerdict(
                is_correct=is_correct,
                is_partial=is_partial,
                reply=str(data["reply"]),
                model_name=str(data.get("_model", "")),
            )
        except (KeyError, ValueError, TypeError):
            if attempt == 1:
                raise

    raise RuntimeError("Некорректная структура JSON для проверки ответа QA")


def verdict_label(verdict: QaVerdict) -> str:
    """Короткий ярлык вердикта для сообщения игроку."""
    if verdict.is_correct:
        return "✅ Верно"
    if verdict.is_partial:
        return "🟡 Частично верно"
    return "❌ Неверно"


__all__ = [
    "QaQuestion",
    "QaVerdict",
    "check_qa_answer",
    "generate_qa_question",
    "verdict_label",
]
