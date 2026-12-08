"""Шаблоны тем и тел email-отчётов, сохраняемые в БД REST core."""
from typing import Any

from core import repo
from core.services.settings_log import log_changes

DEFAULTS = {
    "email_hourly_subject": "{prefix} Добавленные/Изменённые · {period_end}",
    "email_hourly_body": (
        "<h2>Добавленные / Изменённые файлы</h2>"
        "<p><b>Период:</b> {period_start} — {period_end}</p>{rows}"
    ),
    "email_daily_subject": "Ежедневная статистика · {date}",
    "email_daily_body": (
        "<h2>Ежедневная статистика Seafile</h2>"
        "<p><b>Период:</b> {period_start} — {period_end}</p>{rows}"
    ),
}

MAX_LENGTH = 20000


def get_all() -> dict[str, str]:
    """Возвращает действующие шаблоны: дефолты + сохранённые переопределения."""
    stored = repo.get_app_settings()
    result = dict(DEFAULTS)
    for key in result:
        value = stored.get(key)
        if isinstance(value, str) and value:
            result[key] = value
    return result


def validate(payload: dict[str, Any]) -> dict[str, str]:
    """Проверяет входящие шаблоны и возвращает полный набор."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    unknown = sorted(set(payload) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"unknown templates: {', '.join(unknown)}")
    result = get_all()
    for key, value in payload.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a non-empty string")
        if len(value) > MAX_LENGTH:
            raise ValueError(f"{key} is too long (max {MAX_LENGTH} characters)")
        result[key] = value
    return result


def save(payload: dict[str, Any], source: str | None = None) -> dict[str, str]:
    """Сохраняет шаблоны в БД, фиксируя изменения, и возвращает новые значения."""
    old = get_all()
    result = validate(payload)
    repo.set_app_settings(result)
    log_changes("email-templates", old, result, keys=payload.keys(), source=source)
    return get_all()


def render(key: str, **values: Any) -> str:
    """Подставляет значения в шаблон; при ошибке используется дефолт."""
    templates = get_all()
    template = templates.get(key, DEFAULTS.get(key, ""))
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError, AttributeError):
        return DEFAULTS.get(key, "").format(**values)
