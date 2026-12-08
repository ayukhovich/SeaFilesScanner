"""Полное приложение: Flask REST core + Telegram-бот + планировщик.

Flet web UI запускается отдельным процессом (`run_web_only.py`) и ходит в тот
же REST core. Seafile присылает webhook на `POST /api/seafile/webhook`.
"""
import asyncio
import logging
import threading

from aiogram import Dispatcher
from werkzeug.serving import make_server

from bot.bot_logging import LoggingBot, attach_logging
from bot.handlers import router as bot_router
from log_setup import setup_logging
from rest.app import create_app
from scheduler import create_scheduler
from settings import settings

setup_logging("main")
logger = logging.getLogger(__name__)


class _RestServer(threading.Thread):
    """REST core в отдельном потоке, чтобы делить процесс с ботом."""

    def __init__(self) -> None:
        """Создаёт HTTP-сервер; сам поток запускается через start()."""
        super().__init__(daemon=True, name="rest-core")
        self._server = make_server(
            settings.rest_api_host,
            settings.rest_api_port,
            create_app(),
            threaded=True,
        )

    def run(self) -> None:
        """Блокирующе обслуживает HTTP до вызова stop()."""
        logger.info(
            "REST core: http://%s:%s",
            settings.rest_api_host,
            settings.rest_api_port,
        )
        self._server.serve_forever()

    def stop(self) -> None:
        """Останавливает HTTP-сервер и освобождает порт."""
        self._server.shutdown()


async def _run_bot() -> None:
    """Запускает polling и планировщик до остановки процесса."""
    bot = LoggingBot(token=settings.bot_token)
    dp = Dispatcher()
    attach_logging(dp)
    dp.include_router(bot_router)
    scheduler = create_scheduler(bot)
    scheduler.start()
    logger.info("Bot polling + scheduler started")

    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


def main() -> None:
    """Поднимает REST core и передаёт управление боту."""
    rest = _RestServer()
    rest.start()
    try:
        asyncio.run(_run_bot())
    finally:
        rest.stop()
        logger.info("Application stopped")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, SystemExit):
        pass
