"""Общие хелперы тестов: фейковое сообщение Telegram и плоские наборы кнопок."""

from typing import Any

from aiogram import types


class FakeMessage:
    """Фейковый Message: копит ответы и правки и умеет возвращать себя."""

    def __init__(self) -> None:
        self.answers: list[str] = []
        self.edits: list[str] = []
        self.markups: list[types.InlineKeyboardMarkup | None] = []
        self.answer_markups: list[types.InlineKeyboardMarkup | None] = []

    async def answer(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        self.answers.append(text)
        self.answer_markups.append(reply_markup)
        return self

    async def edit_text(
        self,
        text: str,
        reply_markup: types.InlineKeyboardMarkup | None = None,
        **kwargs: Any,
    ) -> "FakeMessage":
        self.edits.append(text)
        self.markups.append(reply_markup)
        return self

    async def edit_reply_markup(
        self, reply_markup: types.InlineKeyboardMarkup | None = None, **kwargs: Any
    ) -> "FakeMessage":
        self.markups.append(reply_markup)
        return self

    async def delete(self) -> None:
        """Сообщение можно удалить (это делает ``run_with_status``)."""


def callbacks_of(markup: types.InlineKeyboardMarkup | None) -> set[str]:
    """Плоский набор ``callback_data`` клавиатуры — без привязки к рядам."""
    if markup is None:
        return set()
    return {
        str(button.callback_data)
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data is not None
    }


def texts_of(markup: types.InlineKeyboardMarkup | None) -> set[str]:
    """Плоский набор текстов кнопок клавиатуры."""
    if markup is None:
        return set()
    return {button.text for row in markup.inline_keyboard for button in row}
