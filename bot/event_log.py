"""Запись действий бота в REST-журнал (БД трогает только REST core)."""
import logging

from bot.api import api
from clients.rest_client import RESTError

logger = logging.getLogger(__name__)


def log_event(
    action: str,
    status: str = "ok",
    chat_id: int | None = None,
    details: str | None = None,
    error: str | None = None,
) -> None:
    """Фиксирует событие бота; проблемы с REST не должны ломать бота."""
    try:
        api.add_bot_log(
            action=action,
            status=status,
            chat_id=chat_id,
            details=details,
            error=error,
        )
    except RESTError as exc:
        logger.warning("Could not write bot log (%s): %s", action, exc.message)
    except Exception as exc:
        logger.warning("Could not write bot log (%s): %s", action, exc)
