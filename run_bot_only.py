"""
Запуск ТОЛЬКО Telegram-бота БЕЗ Seafile.
Работает только с локальной БД (bot.db) и файлами на диске.

Использование:
    python run_bot_only.py
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher

from settings import settings
from database import init_db
from bot_handlers_local import router as bot_router   # ← локальный роутер
from log_setup import setup_logging

setup_logging("bot")
logger = logging.getLogger(__name__)


async def main() -> None:
    init_db()

    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()
    dp.include_router(bot_router)

    try:
        me = await bot.get_me()
        logger.info(f"🤖 Бот @{me.username} (id={me.id}) — режим БЕЗ Seafile")
    except Exception as e:
        logger.error(f"❌ getMe: {e}")
        await bot.session.close()
        return

    logger.info("🔄 Long-polling. Команды: /start, /stats, /sources, /reports")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        logger.info("🛑 Бот остановлен")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass