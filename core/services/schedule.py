"""Чистая логика расписаний сканирования и email без доступа к БД и файлам."""
from datetime import datetime, time, timedelta
from typing import Any


def _window(values: dict[str, Any], weekday: bool, prefix: str) -> dict[str, Any]:
    """Возвращает настройки окна для будня или выходного."""
    name = f"{prefix}_{'weekday' if weekday else 'weekend'}"
    return {
        "enabled": bool(values[f"{name}_enabled"]),
        "start_hour": int(values[f"{name}_start_hour"]),
        "end_hour": int(values[f"{name}_end_hour"]),
    }


def _next_start(values: dict[str, Any], now: datetime, prefix: str) -> datetime:
    """Ищет ближайшее включённое начало окна после текущего момента."""
    for offset in range(8):
        day = (now + timedelta(days=offset)).date()
        window = _window(values, day.weekday() < 5, prefix)
        if not window["enabled"]:
            continue
        start = datetime.combine(day, time(hour=window["start_hour"]))
        if start > now:
            return start
    return now + timedelta(days=1)


def scan_decision(values: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Решает, можно ли сканировать прямо сейчас и когда следующий запуск."""
    current = (now or datetime.now()).replace(second=0, microsecond=0)
    weekday = current.weekday() < 5
    window = _window(values, weekday, "scan")
    interval = int(values["scan_interval_minutes"])

    if not window["enabled"]:
        next_run = _next_start(values, current, "scan")
        return {
            "allowed": False,
            "reason": "weekend-disabled" if not weekday else "weekday-disabled",
            "now": current.isoformat(),
            "interval_minutes": interval,
            "window": window,
            "next_run_at": next_run.isoformat(),
            "wait_seconds": max(1, int((next_run - current).total_seconds())),
        }

    if not window["start_hour"] <= current.hour < window["end_hour"]:
        next_run = _next_start(values, current, "scan")
        return {
            "allowed": False,
            "reason": "outside-window",
            "now": current.isoformat(),
            "interval_minutes": interval,
            "window": window,
            "next_run_at": next_run.isoformat(),
            "wait_seconds": max(1, int((next_run - current).total_seconds())),
        }

    next_run = current + timedelta(minutes=interval)
    if next_run.hour >= window["end_hour"] or next_run.date() != current.date():
        next_run = _next_start(values, current, "scan")
    return {
        "allowed": True,
        "reason": "ok",
        "now": current.isoformat(),
        "interval_minutes": interval,
        "window": window,
        "next_run_at": next_run.isoformat(),
        "wait_seconds": max(1, int((next_run - current).total_seconds())),
    }


def email_send_decision(
    values: dict[str, Any],
    now: datetime | None = None,
    last_sent: datetime | None = None,
) -> dict[str, Any]:
    """Решает, можно ли отправить плановый email по расписанию будней/выходных."""
    current = (now or datetime.now()).replace(second=0, microsecond=0)
    weekday = current.weekday() < 5
    window = _window(values, weekday, "hourly_email")
    interval = int(
        values[
            "hourly_email_weekday_interval_hours"
            if weekday
            else "hourly_email_weekend_interval_hours"
        ]
    )

    def denied(reason: str, next_send: datetime) -> dict[str, Any]:
        return {
            "allowed": False,
            "reason": reason,
            "now": current.isoformat(),
            "interval_hours": interval,
            "window": window,
            "next_send_at": next_send.isoformat(),
            "wait_seconds": max(1, int((next_send - current).total_seconds())),
        }

    if not window["enabled"]:
        return denied(
            "weekday-disabled" if weekday else "weekend-disabled",
            _next_start(values, current, "hourly_email"),
        )
    if not window["start_hour"] <= current.hour < window["end_hour"]:
        return denied("outside-window", _next_start(values, current, "hourly_email"))
    if last_sent and current < last_sent + timedelta(hours=interval):
        return denied("interval-not-elapsed", last_sent + timedelta(hours=interval))

    next_send = current + timedelta(hours=interval)
    return {
        "allowed": True,
        "reason": "ok",
        "now": current.isoformat(),
        "interval_hours": interval,
        "window": window,
        "next_send_at": next_send.isoformat(),
        "wait_seconds": max(1, int((next_send - current).total_seconds())),
    }
