"""Рабочие настройки приложения, сохраняемые в БД REST core."""
from datetime import datetime
from typing import Any

from core import repo
from core.services.settings_log import log_changes
from settings import settings

PUBLIC_KEYS = (
    "scan_interval_minutes",
    "scan_weekday_enabled",
    "scan_weekday_start_hour",
    "scan_weekday_end_hour",
    "scan_weekend_enabled",
    "scan_weekend_start_hour",
    "scan_weekend_end_hour",
    "hourly_email_enabled",
    "hourly_email_weekday_enabled",
    "hourly_email_weekday_start_hour",
    "hourly_email_weekday_end_hour",
    "hourly_email_weekday_interval_hours",
    "hourly_email_weekend_enabled",
    "hourly_email_weekend_start_hour",
    "hourly_email_weekend_end_hour",
    "hourly_email_weekend_interval_hours",
    "hourly_email_send_if_no_changes",
    "hourly_email_attach_documents",
    "bot_table_page_size",
    "bot_report_interval_minutes",
    "bot_morning_report_hour",
    "bot_morning_report_minute",
    "bot_evening_report_hour",
    "bot_evening_report_minute",
    "site_url",
)

LAST_SENT_KEY = "hourly_email_last_sent_at"
FORCE_SCAN_KEY = "force_scan_requested"

# Флаги, которые не заканчиваются на "_enabled".
BOOL_KEYS = {"hourly_email_send_if_no_changes"}

# Целые ключи, у которых нет характерного суффикса "_hour"/"_minutes".
INT_KEYS = {"bot_table_page_size"}


def _defaults() -> dict[str, Any]:
    """Возвращает значения по умолчанию из config.yaml/Settings."""
    return {
        "scan_interval_minutes": settings.import_interval_minutes,
        "scan_weekday_enabled": settings.scan_weekday_enabled,
        "scan_weekday_start_hour": settings.scan_weekday_start_hour,
        "scan_weekday_end_hour": settings.scan_weekday_end_hour,
        "scan_weekend_enabled": settings.scan_weekend_enabled,
        "scan_weekend_start_hour": settings.scan_weekend_start_hour,
        "scan_weekend_end_hour": settings.scan_weekend_end_hour,
        "hourly_email_enabled": settings.hourly_email_enabled,
        "hourly_email_weekday_enabled": True,
        "hourly_email_weekday_start_hour": 8,
        "hourly_email_weekday_end_hour": 22,
        "hourly_email_weekday_interval_hours": settings.hourly_email_interval_hours,
        "hourly_email_weekend_enabled": True,
        "hourly_email_weekend_start_hour": 10,
        "hourly_email_weekend_end_hour": 21,
        "hourly_email_weekend_interval_hours": settings.hourly_email_interval_hours,
        "hourly_email_send_if_no_changes": True,
        "hourly_email_attach_documents": False,
        "bot_table_page_size": 10,
        "bot_report_interval_minutes": settings.periodic_report_interval_minutes,
        "bot_morning_report_hour": settings.morning_report_hour,
        "bot_morning_report_minute": settings.morning_report_minute,
        "bot_evening_report_hour": settings.evening_report_hour,
        "bot_evening_report_minute": settings.evening_report_minute,
        "site_url": settings.site_url or "http://localhost:8090",
    }


def _coerce(key: str, value: Any) -> Any:
    """Приводит значение из БД или запроса к типу настройки."""
    if key.endswith("_enabled") or key in BOOL_KEYS:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"{key} must be a boolean")
    if (
        key.endswith("_hours")
        or key.endswith("_minutes")
        or key.endswith("_hour")
        or key.endswith("_minute")
        or key in INT_KEYS
    ):
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be an integer") from exc
    return str(value).strip()


def get_effective() -> dict[str, Any]:
    """Возвращает действующие настройки: дефолты + сохранённые переопределения."""
    result = _defaults()
    stored = repo.get_app_settings()
    for key in PUBLIC_KEYS:
        if key in stored:
            try:
                result[key] = _coerce(key, stored[key])
            except ValueError:
                continue
    result["site_url"] = result["site_url"].rstrip("/") or "http://localhost:8090"
    return result


def validate(payload: dict[str, Any]) -> dict[str, Any]:
    """Проверяет входящие настройки и возвращает полный валидный набор."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    unknown = sorted(set(payload) - set(PUBLIC_KEYS))
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(unknown)}")

    result = get_effective()
    for key, value in payload.items():
        result[key] = _coerce(key, value)

    ranges = {
        "scan_interval_minutes": (1, 1440),
        "scan_weekday_start_hour": (0, 23),
        "scan_weekday_end_hour": (1, 24),
        "scan_weekend_start_hour": (0, 23),
        "scan_weekend_end_hour": (1, 24),
        "hourly_email_weekday_start_hour": (0, 23),
        "hourly_email_weekday_end_hour": (1, 24),
        "hourly_email_weekday_interval_hours": (1, 24),
        "hourly_email_weekend_start_hour": (0, 23),
        "hourly_email_weekend_end_hour": (1, 24),
        "hourly_email_weekend_interval_hours": (1, 24),
        "bot_table_page_size": (1, 100),
        "bot_report_interval_minutes": (1, 1440),
        "bot_morning_report_hour": (0, 23),
        "bot_morning_report_minute": (0, 59),
        "bot_evening_report_hour": (0, 23),
        "bot_evening_report_minute": (0, 59),
    }
    for key, (minimum, maximum) in ranges.items():
        if not minimum <= result[key] <= maximum:
            raise ValueError(f"{key} must be between {minimum} and {maximum}")
    for prefix in (
        "scan_weekday",
        "scan_weekend",
        "hourly_email_weekday",
        "hourly_email_weekend",
    ):
        if result[f"{prefix}_start_hour"] >= result[f"{prefix}_end_hour"]:
            raise ValueError(f"{prefix} end hour must be greater than start hour")

    site_url = result["site_url"].rstrip("/")
    if not site_url.startswith(("http://", "https://")):
        raise ValueError("site_url must start with http:// or https://")
    result["site_url"] = site_url
    return result


def save(payload: dict[str, Any], source: str | None = None) -> dict[str, Any]:
    """Сохраняет настройки в БД, фиксируя изменения, и возвращает новые значения."""
    old = get_effective()
    result = validate(payload)
    repo.set_app_settings({key: str(result[key]) for key in PUBLIC_KEYS})
    log_changes("settings", old, result, keys=payload.keys(), source=source)
    return get_effective()


def get_last_sent_at() -> datetime | None:
    """Возвращает время последней отправки hourly email."""
    raw = repo.get_app_setting(LAST_SENT_KEY)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def mark_sent(now: datetime | None = None) -> None:
    """Фиксирует время успешной отправки hourly email."""
    value = (now or datetime.now()).replace(microsecond=0).isoformat()
    repo.set_app_setting(LAST_SENT_KEY, value)


def is_force_scan_requested() -> bool:
    """Возвращает True, если UI запросил внеочередное сканирование."""
    return str(repo.get_app_setting(FORCE_SCAN_KEY) or "").strip().lower() in (
        "true", "1", "yes", "on",
    )


def request_force_scan() -> None:
    """Помечает запрос на внеочередное сканирование."""
    repo.set_app_setting(FORCE_SCAN_KEY, "true")


def clear_force_scan() -> None:
    """Снимает запрос на внеочередное сканирование после запуска воркера."""
    repo.set_app_setting(FORCE_SCAN_KEY, "false")
