"""Запуск Telegram-бота и планировщика отчётов через REST core."""
import asyncio
import logging

from aiogram import Dispatcher

from bot.bot_logging import LoggingBot, attach_logging
from bot.handlers import router as bot_router
from clients.rest_client import RESTError
from log_setup import setup_logging
from scheduler import create_scheduler
from settings import settings

setup_logging("bot")
logger = logging.getLogger(__name__)


async def main() -> None:
    """Проверяет REST и Telegram, затем запускает long-polling."""
    bot = LoggingBot(token=settings.bot_token)
    dp = Dispatcher()
    attach_logging(dp)
    dp.include_router(bot_router)

    # Без доступного REST бот бесполезен — падаем раньше polling.
    try:
        from bot.api import api

        api.health()
    except RESTError as exc:
        logger.error("REST core is unavailable at %s: %s", settings.rest_api_url, exc.message)
        await bot.session.close()
        return

    try:
        me = await bot.get_me()
        logger.info("Bot @%s (id=%s) via REST", me.username, me.id)
    except Exception as exc:
        logger.error("getMe failed: %s", exc)
        await bot.session.close()
        return

    # Планировщик нужен и здесь: Docker/local запускают этого воркера без main.py.
    scheduler = create_scheduler(bot)
    scheduler.start()
    logger.info("Long-polling + scheduler started. Commands: /start, /stats, /sources, /scans, /search, /reports")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        logger.info("Bot stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
