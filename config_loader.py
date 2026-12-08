"""Загрузка config.yaml и подготовка плоского окружения для Docker Compose."""
import json
import os
from pathlib import Path
from typing import Any

import yaml

# Основной конфиг лежит рядом с кодом; APP_CONFIG_FILE позволяет подменить его
# для тестов, второго экземпляра приложения или нестандартного развёртывания.
BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = Path(os.getenv("APP_CONFIG_FILE") or BASE_DIR / "config.yaml")

# Карта «секция YAML -> ключ в секции -> имя поля Settings».
# Благодаря ей config.yaml остаётся читаемым, а Settings получает плоские поля.
YAML_TO_SETTINGS: dict[str, dict[str, str]] = {
    "seafile": {
        "url": "seafile_url",
        "timeout": "seafile_timeout",
        "token": "seafile_token",
        "username": "seafile_username",
        "password": "seafile_password",
        "token_cache_file": "seafile_token_cache_file",
    },
    "telegram": {
        "bot_token": "bot_token",
        "morning_report_header": "morning_report_header",
        "evening_report_header": "evening_report_header",
        "periodic_report_header": "periodic_report_header",
    },
    "paths": {
        "input_folder": "input_folder",
        "download_dir": "download_dir",
        "db_path": "db_path",
        "log_dir": "log_dir",
        "test_output_dir": "test_output_dir",
    },
    "scan": {
        "interval_minutes": "import_interval_minutes",
        "include_subdirs": "test_include_subdirs",
        "skip_existing": "test_skip_existing",
        "max_upload_mb": "scan_max_upload_mb",
        "upload_timeout_sec": "scan_upload_timeout_sec",
    },
    "conversion": {
        "libreoffice_bin": "libreoffice_bin",
        "timeout_sec": "convert_timeout_sec",
        "allowed_extensions": "allowed_extensions",
        "convert_extensions": "convert_extensions",
        "source_extensions": "source_extensions",
    },
    "reports": {
        "periodic_interval_minutes": "periodic_report_interval_minutes",
        "morning_hour": "morning_report_hour",
        "morning_minute": "morning_report_minute",
        "evening_hour": "evening_report_hour",
        "evening_minute": "evening_report_minute",
        "file_versions_limit": "file_versions_limit",
        "max_table_rows": "max_table_rows",
    },
    "schedule": {
        "weekday_enabled": "scan_weekday_enabled",
        "weekday_start_hour": "scan_weekday_start_hour",
        "weekday_end_hour": "scan_weekday_end_hour",
        "weekend_enabled": "scan_weekend_enabled",
        "weekend_start_hour": "scan_weekend_start_hour",
        "weekend_end_hour": "scan_weekend_end_hour",
    },
    "email": {
        "enabled": "email_enabled",
        "smtp_host": "smtp_host",
        "smtp_port": "smtp_port",
        "smtp_user": "smtp_user",
        "smtp_password": "smtp_password",
        "from": "email_from",
        "to": "email_to",
        "subject_prefix": "email_subject_prefix",
        "max_attachment_mb": "email_max_attachment_mb",
        "hourly_enabled": "hourly_email_enabled",
        "hourly_interval_hours": "hourly_email_interval_hours",
    },
    "site": {
        "url": "site_url",
    },
    "logging": {
        "level": "log_level",
        "max_files": "log_max_files",
    },
    "rest": {
        "host": "rest_api_host",
        "port": "rest_api_port",
        "url": "rest_api_url",
        "public_url": "rest_api_public_url",
        "token": "rest_api_token",
        "user": "rest_api_user",
        "password": "rest_api_password",
        "session_ttl_minutes": "rest_api_session_ttl_minutes",
    },
    "web": {
        "enabled": "web_ui_enabled",
        "host": "api_host",
        "port": "api_port",
        "title": "web_ui_title",
        "base_url": "web_ui_base_url",
        "user": "web_ui_user",
        "password": "web_ui_password",
    },
    "runtime": {
        "enable_test_endpoints": "enable_test_endpoints",
    },
}

# Эти значения нужны только Docker Compose (порты хоста, каталоги и TZ),
# поэтому они не попадают в модель Settings, но должны быть в .env.
YAML_TO_ENV_EXTRA: dict[str, dict[str, str]] = {
    "rest": {"host_port": "REST_HOST_PORT"},
    "web": {"host_port": "WEB_UI_PORT"},
    "docker": {
        "timezone": "TZ",
        "input_dir": "DOCKER_INPUT_DIR",
        "download_dir": "DOCKER_DOWNLOAD_DIR",
        "db_dir": "DOCKER_DB_DIR",
        "logs_dir": "DOCKER_LOGS_DIR",
        "container_input": "DOCKER_INPUT_CONTAINER",
        "container_download": "DOCKER_DOWNLOAD_CONTAINER",
        "container_db": "DOCKER_DB_CONTAINER",
        "container_logs": "DOCKER_LOGS_CONTAINER",
        "container_scan_tmp": "DOCKER_SCAN_TMP_CONTAINER",
    },
}


def load_raw_config(path: str | Path | None = None) -> dict[str, Any]:
    """Читает YAML; отсутствующий файл считается пустой конфигурацией."""
    config_path = Path(path) if path else CONFIG_FILE
    if not config_path.exists():
        return {}
    with open(config_path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{config_path} must contain a YAML mapping")
    return data


def settings_values(raw: dict[str, Any]) -> dict[str, Any]:
    """Превращает известные секции YAML в аргументы Settings."""
    values: dict[str, Any] = {}
    for section, fields in YAML_TO_SETTINGS.items():
        section_data = raw.get(section) or {}
        if not isinstance(section_data, dict):
            continue
        for key, field in fields.items():
            if key in section_data:
                values[field] = section_data[key]
    return values


def _format_env_value(value: Any) -> str:
    """Приводит значение YAML к безопасной строке для .env."""
    if value is None:
        return ""
    if isinstance(value, bool):
        # Docker Compose и pydantic ожидают true/false, а не Python True/False.
        return "true" if value else "false"
    if isinstance(value, (list, tuple, set)):
        # Списки пишем JSON-массивом: pydantic-settings декодирует complex-поля
        # из окружения до вызова валидаторов.
        return json.dumps(list(value))
    return str(value).replace("\r", " ").replace("\n", " ")


def render_env(raw: dict[str, Any]) -> dict[str, str]:
    """Собирает KEY=VALUE для Docker Compose и .env."""
    env: dict[str, str] = {}
    for section, fields in YAML_TO_SETTINGS.items():
        section_data = raw.get(section) or {}
        if not isinstance(section_data, dict):
            continue
        for key, field in fields.items():
            if key in section_data:
                env[field.upper()] = _format_env_value(section_data[key])
    for section, fields in YAML_TO_ENV_EXTRA.items():
        section_data = raw.get(section) or {}
        if not isinstance(section_data, dict):
            continue
        for key, env_name in fields.items():
            if key in section_data:
                env[env_name] = _format_env_value(section_data[key])
    # Стабильный порядок ключей уменьшает шум в diff и упрощает диагностику.
    return dict(sorted(env.items()))


def write_env(path: str | Path, raw: dict[str, Any]) -> Path:
    """Записывает сгенерированный .env и возвращает путь к нему."""
    target = Path(path)
    lines = [
        "# Сгенерировано из config.yaml через config_tool.py. Не редактировать вручную.",
        *[f"{key}={value}" for key, value in render_env(raw).items()],
        "",
    ]
    target.write_text("\n".join(lines), encoding="utf-8")
    return target
