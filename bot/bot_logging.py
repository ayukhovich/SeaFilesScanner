"""Логирование переписки бота в REST-журнал.

Входящие сообщения перехватываются middleware, исходящие — обёрткой над
aiogram.Bot, поэтому не нужно добавлять вызовы в каждый хендлер.
"""
import asyncio

from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message

from bot.event_log import log_event


def _preview(value: object, limit: int = 3500) -> str:
    """Ограничивает текст до лимита REST (details режется на 4000)."""
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…"


class LoggingBot(Bot):
    """Bot, который пишет все пользовательские отправки в bot_log."""

    async def _logged_send(self, kind: str, chat_id: int | None,
                           details: str, func, *args, **kwargs):
        """Вызывает метод aiogram и фиксирует успех/ошибку отправки."""
        text = _preview(f"{kind}: {details}")
        try:
            result = await func(*args, **kwargs)
        except Exception as exc:
            await asyncio.to_thread(
                log_event, "message_out", status="error", chat_id=chat_id,
                details=text, error=str(exc),
            )
            raise
        await asyncio.to_thread(
            log_event, "message_out", chat_id=chat_id, details=text
        )
        return result

    async def send_message(self, chat_id, text, *args, **kwargs):
        """Логирует обычный текст/отчёты."""
        return await self._logged_send(
            "send_message", chat_id, text,
            super().send_message, chat_id, text, *args, **kwargs,
        )

    async def send_document(self, chat_id, document, *args, **kwargs):
        """Логирует отправку PDF/исходников (без самих байтов)."""
        name = (
            getattr(document, "filename", None)
            or getattr(document, "file_name", None)
            or str(document)
        )
        caption = kwargs.get("caption")
        details = f"Файл: {name}"
        if caption:
            details += f"\nПодпись: {caption}"
        return await self._logged_send(
            "send_document", chat_id, details,
            super().send_document, chat_id, document, *args, **kwargs,
        )

    async def send_rich_message(self, chat_id, rich_message, *args, **kwargs):
        """Логирует rich-таблицы и экраны бота."""
        html = getattr(rich_message, "html", str(rich_message))
        return await self._logged_send(
            "send_rich_message", chat_id, html,
            super().send_rich_message, chat_id, rich_message, *args, **kwargs,
        )

    async def edit_message_text(self, chat_id=None, message_id=None,
                                inline_message_id=None, text=None,
                                *args, **kwargs):
        """Логирует редактирование уже показанного сообщения."""
        content = text or inline_message_id or ""
        return await self._logged_send(
            "edit_message_text", chat_id, content,
            super().edit_message_text,
            chat_id=chat_id, message_id=message_id,
            inline_message_id=inline_message_id, text=text,
            *args, **kwargs,
        )

    async def answer_callback_query(self, callback_query_id, text=None, *args, **kwargs):
        """Логирует только видимые пользователю ответы на кнопки."""
        if not text:
            return await super().answer_callback_query(
                callback_query_id, text, *args, **kwargs
            )
        return await self._logged_send(
            "callback_answer", None, text,
            super().answer_callback_query, callback_query_id, text, *args, **kwargs,
        )


class BotLogMiddleware(BaseMiddleware):
    """Пишет входящие сообщения и нажатия кнопок в bot_log."""

    async def __call__(self, handler, event, data):
        chat_id: int | None = None
        details: str | None = None

        if isinstance(event, Message):
            chat_id = event.chat.id if event.chat else None
            text = event.text or event.caption or ""
            kind = "команда" if text.startswith("/") else "сообщение"
            details = f"{kind}: {text}" if text else f"{kind} без текста"
        elif isinstance(event, CallbackQuery):
            message = event.message
            chat_id = message.chat.id if message and message.chat else None
            details = f"нажатие кнопки: {event.data}"

        if details:
            await asyncio.to_thread(
                log_event, "message_in", status="info", chat_id=chat_id,
                details=_preview(details),
            )
        return await handler(event, data)


def attach_logging(dp) -> None:
    """Подключает middleware для входящих сообщений и кнопок."""
    middleware = BotLogMiddleware()
    dp.message.middleware(middleware)
    dp.callback_query.middleware(middleware)
