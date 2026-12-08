"""Регистрация плановых Telegram- и email-отчётов в APScheduler.

Расписание берётся из рабочих настроек REST и подхватывается без перезапуска
бота: раз в минуту задания пересоздаются, если настройки изменились.
"""
import logging
from datetime import datetime, timedelta

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot.api import api
from bot.reports import (
    send_daily_email_report,
    send_daily_report,
    send_hourly_email_report,
    send_periodic_report,
)
from clients.rest_client import RESTError
from settings import settings

logger = logging.getLogger(__name__)

JOB_PERIODIC = "periodic_report"
JOB_MORNING = "morning_report"
JOB_EVENING = "evening_report"
JOB_DAILY_EMAIL = "daily_email_report"
JOB_HOURLY_EMAIL = "hourly_email_report"
JOB_SYNC = "settings_sync"


def _runtime_values() -> dict:
    """Возвращает настройки из REST; при сбое — пустой словарь."""
    try:
        return api.app_settings()
    except RESTError as exc:
        logger.warning("Не удалось прочитать рабочие настройки: %s", exc.message)
        return {}


def _as_int(values: dict, key: str, fallback: int, low: int, high: int) -> int:
    """Безопасно достаёт целое число из настроек с ограничением диапазона."""
    try:
        value = int(values.get(key, fallback))
    except (TypeError, ValueError):
        return fallback
    return value if low <= value <= high else fallback


def _desired(values: dict) -> dict:
    """Приводит настройки к параметрам триггеров APScheduler."""
    return {
        "interval": _as_int(
            values, "bot_report_interval_minutes",
            settings.periodic_report_interval_minutes, 1, 1440,
        ),
        "morning": (
            _as_int(values, "bot_morning_report_hour", settings.morning_report_hour, 0, 23),
            _as_int(values, "bot_morning_report_minute", settings.morning_report_minute, 0, 59),
        ),
        "evening": (
            _as_int(values, "bot_evening_report_hour", settings.evening_report_hour, 0, 23),
            _as_int(values, "bot_evening_report_minute", settings.evening_report_minute, 0, 59),
        ),
    }


def create_scheduler(bot: Bot) -> AsyncIOScheduler:
    """Создаёт задания и синхронизирует их с настройками из REST."""
    scheduler = AsyncIOScheduler()
    state = _desired(_runtime_values())

    scheduler.add_job(
        send_periodic_report, "interval", minutes=state["interval"],
        id=JOB_PERIODIC, args=[bot], max_instances=1, coalesce=True,
    )
    # Утренний отчёт охватывает вчерашний день.
    scheduler.add_job(
        send_daily_report, "cron",
        hour=state["morning"][0], minute=state["morning"][1],
        id=JOB_MORNING, args=[bot, True], max_instances=1, coalesce=True,
    )
    # Вечерний отчёт подводит итоги текущего дня.
    scheduler.add_job(
        send_daily_report, "cron",
        hour=state["evening"][0], minute=state["evening"][1],
        id=JOB_EVENING, args=[bot, False], max_instances=1, coalesce=True,
    )
    # Email отправляем сразу после вечернего Telegram-отчёта.
    scheduler.add_job(
        send_daily_email_report, "cron",
        hour=state["evening"][0], minute=(state["evening"][1] + 1) % 60,
        id=JOB_DAILY_EMAIL, max_instances=1, coalesce=True,
    )
    # REST сам проверяет включение и интервал из БД, поэтому задание частое.
    scheduler.add_job(
        send_hourly_email_report, "interval", minutes=10, jitter=60,
        id=JOB_HOURLY_EMAIL, max_instances=1, coalesce=True,
    )

    async def sync_schedule() -> None:
        """Подхватывает изменения настроек из webReact или самого бота."""
        nonlocal state
        desired = _desired(_runtime_values())
        if desired == state:
            return
        scheduler.reschedule_job(
            JOB_PERIODIC, trigger="interval", minutes=desired["interval"]
        )
        scheduler.reschedule_job(
            JOB_MORNING, trigger="cron",
            hour=desired["morning"][0], minute=desired["morning"][1],
        )
        scheduler.reschedule_job(
            JOB_EVENING, trigger="cron",
            hour=desired["evening"][0], minute=desired["evening"][1],
        )
        scheduler.reschedule_job(
            JOB_DAILY_EMAIL, trigger="cron",
            hour=desired["evening"][0],
            minute=(desired["evening"][1] + 1) % 60,
        )
        state = desired
        logger.info("Расписание отчётов обновлено: %s", desired)

    scheduler.add_job(
        sync_schedule, "interval", minutes=1, id=JOB_SYNC,
        next_run_time=datetime.now() + timedelta(seconds=15),
        max_instances=1, coalesce=True,
    )
    return scheduler
