"""Рукописная OpenAPI 3-спецификация для Flask REST core."""
from typing import Any


def _q(name: str, description: str, schema: dict | None = None, required: bool = False) -> dict:
    """Описывает query-параметр."""
    return {
        "name": name,
        "in": "query",
        "required": required,
        "description": description,
        "schema": schema or {"type": "string"},
    }


def _path(name: str, description: str, schema: dict | None = None) -> dict:
    """Описывает path-параметр."""
    return {
        "name": name,
        "in": "path",
        "required": True,
        "description": description,
        "schema": schema or {"type": "string"},
    }


def _int(default: int | None = None, minimum: int | None = None,
         maximum: int | None = None) -> dict:
    """Собирает integer-схему с необязательными границами."""
    schema: dict[str, Any] = {"type": "integer"}
    if default is not None:
        schema["default"] = default
    if minimum is not None:
        schema["minimum"] = minimum
    if maximum is not None:
        schema["maximum"] = maximum
    return schema


def _op(tag: str, summary: str, *, params: list[dict] | None = None,
        body: dict | None = None, ok: dict | None = None,
        secured: bool = True) -> dict:
    """Создаёт описание операции; защищённые операции получают 401."""
    operation: dict[str, Any] = {
        "tags": [tag],
        "summary": summary,
        "responses": {"200": ok or {"description": "OK"}},
    }
    if params:
        operation["parameters"] = params
    if body:
        operation["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": body}},
        }
    if secured:
        operation["security"] = [{"bearerAuth": []}, {"apiToken": []}]
        operation["responses"]["401"] = {"description": "Unauthorized"}
    return operation


def _json_ref(name: str) -> dict:
    """Ответ 200 со ссылкой на схему из components."""
    return {
        "description": "OK",
        "content": {
            "application/json": {
                "schema": {"$ref": f"#/components/schemas/{name}"}
            }
        },
    }


def _pdf_response() -> dict:
    """Бинарный ответ с PDF."""
    return {
        "description": "PDF file",
        "content": {
            "application/pdf": {"schema": {"type": "string", "format": "binary"}}
        },
    }


def _file_response() -> dict:
    """Бинарный ответ со скачиваемым файлом."""
    return {
        "description": "File download",
        "content": {
            "application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }
        },
    }


def _submit_scan_op(operation: dict) -> dict:
    """Добавляет multipart-схему загрузки PDF/исходника от scan worker."""
    operation["requestBody"] = {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": [
                        "run_id", "original_name", "relative_path", "sha256",
                        "crc32", "source_size", "status",
                    ],
                    "properties": {
                        "run_id": {"type": "integer"},
                        "original_name": {"type": "string"},
                        "relative_path": {"type": "string"},
                        "sha256": {"type": "string"},
                        "crc32": {"type": "string"},
                        "source_size": {"type": "integer"},
                        "status": {
                            "type": "string",
                            "enum": ["success", "copied", "skipped", "failed"],
                        },
                        "duration_ms": {"type": "integer", "default": 0},
                        "error": {"type": "string"},
                        "file_created_at": {"type": "string"},
                        "pdf": {"type": "string", "format": "binary"},
                        "source": {"type": "string", "format": "binary"},
                    },
                }
            }
        },
    }
    return operation


def build_openapi_spec() -> dict:
    """Возвращает полную спецификацию для /openapi.json и Swagger UI."""
    paging = [
        _q("limit", "Page size", _int(100, 1, 5000)),
        _q("offset", "Offset", _int(0, 0)),
    ]

    paths: dict[str, dict] = {
        # ----- Auth -----
        "/api/auth/login": {
            "post": _op(
                "Auth",
                "Log in and receive a short-lived bearer token",
                secured=False,
                body={"$ref": "#/components/schemas/LoginRequest"},
                ok=_json_ref("TokenResponse"),
            )
        },
        "/api/auth/logout": {
            "post": _op(
                "Auth",
                "Revoke the current session token",
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/auth/me": {
            "get": _op(
                "Auth",
                "Check the current token",
                ok=_json_ref("MeResponse"),
            )
        },
        # ----- Core -----
        "/api/health": {
            "get": _op("Core", "Service and configuration health")
        },
        "/api/tg-users": {
            "get": _op("Core", "List Telegram users", ok=_json_ref("TgUserListResponse")),
            "post": _op(
                "Core",
                "Add a Telegram user",
                body={"$ref": "#/components/schemas/TgUserRequest"},
            ),
        },
        "/api/notifications/pending": {
            "get": _op("Core", "Processed/deleted files not acknowledged yet")
        },
        "/api/notifications/ack": {
            "post": _op(
                "Core",
                "Acknowledge processed/deleted notifications",
                body={"$ref": "#/components/schemas/AckRequest"},
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/stats": {
            "get": _op(
                "Core",
                "Statistics for a tab",
                params=[
                    _q(
                        "tab",
                        "Tab name",
                        {
                            "type": "string",
                            "enum": ["processed", "recent", "deleted", "sources"],
                            "default": "processed",
                        },
                    ),
                    _q("folder", "Folder filter"),
                ],
            )
        },
        "/api/processed": {
            "get": _op(
                "Core",
                "List processed files",
                params=paging + [_q("folder", "Folder filter")],
            )
        },
        "/api/deleted": {
            "get": _op("Core", "List deleted files", params=paging)
        },
        "/api/processed/{file_id}": {
            "get": _op(
                "Core",
                "Processed file with its source versions",
                params=[_path("file_id", "Processed file ID", _int(1, 1))],
            )
        },
        "/api/processed/{file_id}/sources": {
            "get": _op(
                "Core",
                "Source versions for a processed file",
                params=[_path("file_id", "Processed file ID", _int(1, 1))],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/processed/{file_id}/download": {
            "get": _op(
                "Core",
                "Download the processed PDF",
                params=[_path("file_id", "Processed file ID", _int(1, 1))],
                ok=_pdf_response(),
            )
        },
        "/api/search": {
            "get": _op(
                "Core",
                "Search processed files or source groups",
                params=[
                    _q("q", "Search text", required=True),
                    _q(
                        "tab",
                        "Search scope",
                        {
                            "type": "string",
                            "enum": ["processed", "sources"],
                            "default": "processed",
                        },
                    ),
                ]
                + paging,
            )
        },
        # ----- Sources -----
        "/api/sources": {
            "get": _op(
                "Sources",
                "List source groups with versions",
                params=[
                    _q("limit", "Page size", _int(100, 1, 100)),
                    _q("offset", "Offset", _int(0, 0)),
                    _q(
                        "sort",
                        "Sort order",
                        {
                            "type": "string",
                            "enum": ["name", "folder", "versions", "date", "size"],
                            "default": "name",
                        },
                    ),
                    _q("folder", "Folder filter"),
                ],
            )
        },
        "/api/sources/{source_id}": {
            "get": _op(
                "Sources",
                "Source version details",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
            )
        },
        "/api/sources/{source_id}/versions": {
            "get": _op(
                "Sources",
                "All versions for a source path",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/sources/{source_id}/pdf-exists": {
            "get": _op(
                "Sources",
                "Check whether a converted PDF exists",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
            )
        },
        "/api/sources/{source_id}/download": {
            "get": _op(
                "Sources",
                "Download the source file",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
                ok=_file_response(),
            )
        },
        "/api/sources/{source_id}/pdf": {
            "get": _op(
                "Sources",
                "Download the converted PDF for a source version",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
                ok=_pdf_response(),
            )
        },
        # ----- Scans -----
        "/api/scans/status": {
            "get": _op(
                "Scans",
                "Current scan status, schedule and worker state",
                ok=_json_ref("ScanStatus"),
            )
        },
        "/api/scans/force": {
            "post": _op(
                "Scans",
                "Request an out-of-schedule scan run",
                ok=_json_ref("ForceScanResponse"),
            )
        },
        "/api/scans/force/clear": {
            "post": _op(
                "Scans",
                "Clear a forced scan request after the worker starts",
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/scans/days": {
            "get": _op(
                "Scans",
                "List scan days",
                params=[
                    _q("limit", "Page size", _int(30, 1, 100)),
                    _q("offset", "Offset", _int(0, 0)),
                ],
            )
        },
        "/api/scans/days/{day}": {
            "get": _op(
                "Scans",
                "Scan day summary, runs and files",
                params=[
                    _path("day", "Day in YYYY-MM-DD format"),
                    _q("run_limit", "Runs page size", _int(50, 1, 100)),
                    _q("run_offset", "Runs offset", _int(0, 0)),
                    _q("file_limit", "Files page size", _int(50, 1, 200)),
                    _q("file_offset", "Files offset", _int(0, 0)),
                    _q(
                        "status",
                        "Comma-separated file status filter (e.g. added,changed)",
                        {"type": "string"},
                    ),
                    _q(
                        "search",
                        "Substring search in file name or path",
                        {"type": "string"},
                    ),
                    _q(
                        "sort_by",
                        "File sort column",
                        {
                            "type": "string",
                            "enum": ["run_id", "started_at", "original_name", "action", "status"],
                        },
                    ),
                    _q(
                        "sort_order",
                        "File sort direction",
                        {"type": "string", "enum": ["asc", "desc"], "default": "desc"},
                    ),
                ],
            )
        },
        "/api/scans/days/{day}/runs": {
            "get": _op(
                "Scans",
                "Scan runs for a day with new, changed and converted file lists",
                params=[
                    _path("day", "Day in YYYY-MM-DD format"),
                    _q("limit", "Runs page size", _int(50, 1, 100)),
                    _q("offset", "Runs offset", _int(0, 0)),
                    _q("file_limit", "Max files per run per category", _int(100, 1, 200)),
                ],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/scans/runs/{run_id}": {
            "get": _op(
                "Scans",
                "Scan run with files",
                params=[
                    _path("run_id", "Scan run ID", _int(1, 1)),
                    _q("file_limit", "Files page size", _int(100, 1, 200)),
                    _q("file_offset", "Files offset", _int(0, 0)),
                ],
            )
        },
        "/api/scans/runs/{run_id}/files": {
            "get": _op(
                "Scans",
                "Files for a scan run",
                params=[
                    _path("run_id", "Scan run ID", _int(1, 1)),
                    _q("limit", "Page size", _int(100, 1, 200)),
                    _q("offset", "Offset", _int(0, 0)),
                ],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/scans/files/{file_id}": {
            "get": _op(
                "Scans",
                "Scan file details",
                params=[_path("file_id", "Scan file ID", _int(1, 1))],
            )
        },
        "/api/scans/files/{file_id}/open": {
            "get": _op(
                "Scans",
                "Resolve a scan file to a PDF or source download",
                params=[_path("file_id", "Scan file ID", _int(1, 1))],
            )
        },
        "/api/scans/files/{file_id}/pdf": {
            "get": _op(
                "Scans",
                "Download the PDF for a scan file",
                params=[_path("file_id", "Scan file ID", _int(1, 1))],
                ok=_pdf_response(),
            )
        },
        "/api/scans/files/{file_id}/versions": {
            "get": _op(
                "Scans",
                "Source versions for a scan file",
                params=[_path("file_id", "Scan file ID", _int(1, 1))],
                ok=_json_ref("ItemsResponse"),
            )
        },
        # ----- Settings -----
        "/api/settings": {
            "get": _op("Settings", "Get runtime scan, email and bot settings", ok=_json_ref("AppSettings")),
            "put": _op(
                "Settings",
                "Update runtime settings without restarting workers or bot",
                body={"$ref": "#/components/schemas/AppSettings"},
                ok=_json_ref("AppSettings"),
            ),
        },
        "/api/settings/scan-decision": {
            "get": _op(
                "Settings",
                "Ask whether a scan should run now",
                params=[_q("at", "Optional ISO datetime to evaluate")],
                ok=_json_ref("ScanDecision"),
            )
        },
        "/api/email-templates": {
            "get": _op(
                "Settings",
                "Get email subject and body templates",
                ok=_json_ref("EmailTemplates"),
            ),
            "put": _op(
                "Settings",
                "Update email subject and body templates",
                body={"$ref": "#/components/schemas/EmailTemplates"},
                ok=_json_ref("EmailTemplates"),
            ),
        },
        # ----- Logs -----
        "/api/logs/email": {
            "get": _op(
                "Logs",
                "List email send attempts (sent, failed and skipped)",
                params=[
                    _q("limit", "Page size", _int(50, 1, 500)),
                    _q("offset", "Offset", _int(0, 0)),
                    _q("status", "Filter by status: sent, failed or skipped"),
                    _q("reason", "Filter by reason: hourly_report, daily_report, ..."),
                    _q("mail_type", "Filter by type: planned or unscheduled"),
                ],
                ok=_json_ref("EmailLogResponse"),
            )
        },
        "/api/logs/settings": {
            "get": _op(
                "Logs",
                "List runtime settings and email template changes",
                params=[
                    _q("limit", "Page size", _int(50, 1, 500)),
                    _q("offset", "Offset", _int(0, 0)),
                    _q("scope", "Filter by scope: settings or email-templates"),
                ],
                ok=_json_ref("SettingsChangeLogResponse"),
            )
        },
        "/api/logs/bot": {
            "get": _op(
                "Logs",
                "List Telegram bot actions, reports and errors",
                params=[
                    _q("limit", "Page size", _int(50, 1, 500)),
                    _q("offset", "Offset", _int(0, 0)),
                    _q("status", "Filter by status: ok, error or info"),
                    _q("action", "Filter by action: start, cmd_*, search, report_*"),
                    _q("chat_id", "Filter by Telegram chat id", _int()),
                ],
                ok=_json_ref("BotLogResponse"),
            ),
            "post": _op(
                "Logs",
                "Add a Telegram bot action to the log",
                body={"$ref": "#/components/schemas/BotLogRequest"},
                ok=_json_ref("OkResponse"),
            ),
        },
        # ----- Actions -----
        "/api/email/processed/{file_id}": {
            "post": _op(
                "Actions",
                "Email a processed PDF and its source",
                params=[_path("file_id", "Processed file ID", _int(1, 1))],
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/email/source/{source_id}": {
            "post": _op(
                "Actions",
                "Email one source version",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/email/source/{source_id}/all": {
            "post": _op(
                "Actions",
                "Email all versions of a source",
                params=[_path("source_id", "Source version ID", _int(1, 1))],
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/reports/periodic": {
            "get": _op("Actions", "Periodic report HTML", ok=_json_ref("HtmlResponse"))
        },
        "/api/reports/morning": {
            "get": _op("Actions", "Morning report HTML", ok=_json_ref("HtmlResponse"))
        },
        "/api/reports/evening": {
            "get": _op("Actions", "Evening report HTML", ok=_json_ref("HtmlResponse"))
        },
        "/api/reports/email-test": {
            "post": _op("Actions", "Send the daily email report now", ok=_json_ref("OkResponse"))
        },
        "/api/reports/hourly-email": {
            "post": _op(
                "Actions",
                "Send the configured added/changed files email",
                ok=_json_ref("HourlyEmailResponse"),
            )
        },
        "/api/seafile/libraries": {
            "get": _op("Actions", "List Seafile libraries", ok=_json_ref("ItemsResponse"))
        },
        "/api/seafile/libraries/{repo_id}/dir": {
            "get": _op(
                "Actions",
                "List a Seafile directory",
                params=[
                    _path("repo_id", "Seafile repository ID"),
                    _q("path", "Directory path", {"type": "string", "default": "/"}),
                ],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/seafile/libraries/{repo_id}/history": {
            "get": _op(
                "Actions",
                "File history from Seafile",
                params=[
                    _path("repo_id", "Seafile repository ID"),
                    _q("path", "File path", required=True),
                ],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/seafile/download": {
            "get": _op(
                "Actions",
                "Download a file from Seafile",
                params=[
                    _q("repo_id", "Seafile repository ID", required=True),
                    _q("path", "File path", required=True),
                    _q("commit_id", "Optional commit ID"),
                ],
                ok=_file_response(),
            )
        },
        "/api/import/run": {
            "post": _op("Actions", "Run a batch import now")
        },
        "/api/import/stats": {
            "get": _op(
                "Actions",
                "Recent batch import results",
                params=[_q("limit", "Page size", _int(50, 1, 500))],
                ok=_json_ref("ItemsResponse"),
            )
        },
        "/api/seafile/webhook": {
            "post": _op(
                "Actions",
                "Seafile webhook (also accepts ?token= for POST)",
                body={"type": "object", "additionalProperties": True},
            )
        },
        # ----- Remote scan worker -----
        "/api/scan/runs": {
            "post": _op(
                "Scan worker",
                "Start a remote scan run",
                body={"$ref": "#/components/schemas/ScanStartRequest"},
                ok=_json_ref("ScanRunResponse"),
            )
        },
        "/api/scan/runs/{run_id}/finish": {
            "post": _op(
                "Scan worker",
                "Finish a remote scan run",
                params=[_path("run_id", "Scan run ID", _int(1, 1))],
                body={"$ref": "#/components/schemas/ScanFinishRequest"},
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/scan/runs/{run_id}/heartbeat": {
            "post": _op(
                "Scan worker",
                "Extend a running remote scan run (heartbeat)",
                params=[_path("run_id", "Scan run ID", _int(1, 1))],
                ok=_json_ref("OkResponse"),
            )
        },
        "/api/scan/check": {
            "post": _op(
                "Scan worker",
                "Check whether a remote file changed",
                body={"$ref": "#/components/schemas/ScanCheckRequest"},
                ok=_json_ref("ScanCheckResponse"),
            )
        },
        "/api/scan/submit": {
            "post": _submit_scan_op(
                _op(
                    "Scan worker",
                    "Upload a scan result, PDF and source version",
                    ok=_json_ref("ScanSubmitResponse"),
                )
            )
        },
    }

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Seafiles Bot REST API",
            "version": "1.0.0",
            "description": (
                "REST core for the Seafile bot and Flet web UI. "
                "Use POST /api/auth/login to obtain a session token, or send "
                "the static REST_API_TOKEN as a bearer token."
            ),
        },
        "servers": [{"url": "/"}],
        "tags": [
            {"name": "Auth", "description": "Login and session tokens"},
            {"name": "Core", "description": "Health, users, stats and files"},
            {"name": "Sources", "description": "Versioned source files"},
            {"name": "Scans", "description": "Scan history"},
            {"name": "Scan worker", "description": "Remote scan uploads"},
            {"name": "Actions", "description": "Email, reports, Seafile and import"},
            {"name": "Settings", "description": "Runtime scan and email settings"},
            {
                "name": "Logs",
                "description": "Email send log, settings change log and Telegram bot log",
            },
        ],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "REST token",
                },
                "apiToken": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Token",
                },
            },
            "schemas": {
                "LoginRequest": {
                    "type": "object",
                    "required": ["username", "password"],
                    "properties": {
                        "username": {"type": "string"},
                        "password": {"type": "string", "format": "password"},
                    },
                },
                "TokenResponse": {
                    "type": "object",
                    "properties": {
                        "access_token": {"type": "string"},
                        "token_type": {"type": "string", "example": "Bearer"},
                        "expires_in": {"type": "integer", "example": 28800},
                    },
                },
                "MeResponse": {
                    "type": "object",
                    "properties": {"authenticated": {"type": "boolean"}},
                },
                "OkResponse": {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                },
                "ItemsResponse": {
                    "type": "object",
                    "properties": {
                        "items": {"type": "array", "items": {}},
                        "total": {"type": "integer"},
                    },
                },
                "HtmlResponse": {
                    "type": "object",
                    "properties": {"html": {"type": "string"}},
                },
                "AppSettings": {
                    "type": "object",
                    "properties": {
                        "scan_interval_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
                        "scan_weekday_enabled": {"type": "boolean"},
                        "scan_weekday_start_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "scan_weekday_end_hour": {"type": "integer", "minimum": 1, "maximum": 24},
                        "scan_weekend_enabled": {"type": "boolean"},
                        "scan_weekend_start_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "scan_weekend_end_hour": {"type": "integer", "minimum": 1, "maximum": 24},
                        "hourly_email_enabled": {"type": "boolean"},
                        "hourly_email_weekday_enabled": {"type": "boolean"},
                        "hourly_email_weekday_start_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "hourly_email_weekday_end_hour": {"type": "integer", "minimum": 1, "maximum": 24},
                        "hourly_email_weekday_interval_hours": {"type": "integer", "minimum": 1, "maximum": 24},
                        "hourly_email_weekend_enabled": {"type": "boolean"},
                        "hourly_email_weekend_start_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "hourly_email_weekend_end_hour": {"type": "integer", "minimum": 1, "maximum": 24},
                        "hourly_email_weekend_interval_hours": {"type": "integer", "minimum": 1, "maximum": 24},
                        "hourly_email_send_if_no_changes": {"type": "boolean"},
                        "hourly_email_attach_documents": {"type": "boolean"},
                        "bot_table_page_size": {"type": "integer", "minimum": 1, "maximum": 100},
                        "bot_report_interval_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
                        "bot_morning_report_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "bot_morning_report_minute": {"type": "integer", "minimum": 0, "maximum": 59},
                        "bot_evening_report_hour": {"type": "integer", "minimum": 0, "maximum": 23},
                        "bot_evening_report_minute": {"type": "integer", "minimum": 0, "maximum": 59},
                        "site_url": {"type": "string", "example": "http://localhost:8090"},
                    },
                },
                "ScanDecision": {
                    "type": "object",
                    "properties": {
                        "allowed": {"type": "boolean"},
                        "reason": {"type": "string"},
                        "now": {"type": "string"},
                        "interval_minutes": {"type": "integer"},
                        "window": {"type": "object"},
                        "next_run_at": {"type": "string"},
                        "wait_seconds": {"type": "integer"},
                        "running": {"type": "boolean"},
                        "active_run_id": {"type": "integer"},
                        "force": {"type": "boolean"},
                    },
                },
                "ScanStatus": {
                    "type": "object",
                    "properties": {
                        "running": {"type": "boolean"},
                        "active_run": {"type": "object"},
                        "active_run_id": {"type": "integer"},
                        "progress": {
                            "type": "object",
                            "nullable": True,
                            "properties": {
                                "processed": {"type": "integer"},
                                "total": {"type": "integer", "nullable": True},
                                "percent": {"type": "integer", "nullable": True},
                            },
                        },
                        "last_run": {"type": "object"},
                        "last_scan_at": {"type": "string"},
                        "force_requested": {"type": "boolean"},
                        "allowed": {"type": "boolean"},
                        "reason": {"type": "string"},
                        "now": {"type": "string"},
                        "next_run_at": {"type": "string"},
                        "wait_seconds": {"type": "integer"},
                    },
                },
                "ForceScanResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean"},
                        "queued": {"type": "boolean"},
                        "running": {"type": "boolean"},
                    },
                },
                "HourlyEmailResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean"},
                        "sent": {"type": "boolean"},
                        "error": {"type": "string"},
                    },
                },
                "EmailTemplates": {
                    "type": "object",
                    "properties": {
                        "email_hourly_subject": {"type": "string"},
                        "email_hourly_body": {"type": "string"},
                        "email_daily_subject": {"type": "string"},
                        "email_daily_body": {"type": "string"},
                    },
                },
                "EmailLogEntry": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "created_at": {"type": "string"},
                        "status": {"type": "string", "enum": ["sent", "failed", "skipped"]},
                        "reason": {"type": "string"},
                        "mail_type": {"type": "string", "enum": ["planned", "unscheduled"]},
                        "recipients": {"type": "string"},
                        "subject": {"type": "string"},
                        "message_body": {"type": "string"},
                        "details": {"type": "string"},
                        "error": {"type": "string"},
                        "attachments": {"type": "integer"},
                    },
                },
                "EmailLogResponse": {
                    "type": "object",
                    "properties": {
                        "total": {"type": "integer"},
                        "limit": {"type": "integer"},
                        "offset": {"type": "integer"},
                        "status": {"type": "string"},
                        "reason": {"type": "string"},
                        "mail_type": {"type": "string"},
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/EmailLogEntry"},
                        },
                    },
                },
                "SettingsChangeLogEntry": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "created_at": {"type": "string"},
                        "scope": {"type": "string"},
                        "source": {"type": "string"},
                        "changes": {
                            "type": "string",
                            "description": "JSON object: key -> {old, new}",
                        },
                    },
                },
                "SettingsChangeLogResponse": {
                    "type": "object",
                    "properties": {
                        "total": {"type": "integer"},
                        "limit": {"type": "integer"},
                        "offset": {"type": "integer"},
                        "scope": {"type": "string"},
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/SettingsChangeLogEntry"},
                        },
                    },
                },
                "BotLogEntry": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "created_at": {"type": "string"},
                        "chat_id": {"type": "integer"},
                        "action": {"type": "string"},
                        "status": {"type": "string", "enum": ["ok", "error", "info"]},
                        "details": {"type": "string"},
                        "error": {"type": "string"},
                    },
                },
                "BotLogResponse": {
                    "type": "object",
                    "properties": {
                        "total": {"type": "integer"},
                        "limit": {"type": "integer"},
                        "offset": {"type": "integer"},
                        "status": {"type": "string"},
                        "action": {"type": "string"},
                        "chat_id": {"type": "integer"},
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/BotLogEntry"},
                        },
                    },
                },
                "BotLogRequest": {
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string"},
                        "status": {
                            "type": "string",
                            "enum": ["ok", "error", "info"],
                            "default": "ok",
                        },
                        "chat_id": {"type": "integer"},
                        "details": {"type": "string"},
                        "error": {"type": "string"},
                    },
                },
                "TgUserEntry": {
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "integer"},
                        "added_at": {"type": "string"},
                    },
                },
                "TgUserListResponse": {
                    "type": "object",
                    "properties": {
                        "total": {"type": "integer"},
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/TgUserEntry"},
                        },
                    },
                },
                "TgUserRequest": {
                    "type": "object",
                    "required": ["chat_id"],
                    "properties": {"chat_id": {"type": "integer"}},
                },
                "AckRequest": {
                    "type": "object",
                    "properties": {
                        "processed": {
                            "type": "array",
                            "items": {"type": "integer"},
                        },
                        "deleted": {
                            "type": "array",
                            "items": {"type": "integer"},
                        },
                    },
                },
                "ScanStartRequest": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string", "default": "remote"},
                        "total": {
                            "type": "integer",
                            "minimum": 0,
                            "description": "Total files discovered by the worker",
                        },
                    },
                },
                "ScanFinishRequest": {
                    "type": "object",
                    "properties": {
                        "stats": {"type": "object"},
                        "error": {"type": "string"},
                    },
                },
                "ScanCheckRequest": {
                    "type": "object",
                    "required": ["original_name", "relative_path", "sha256"],
                    "properties": {
                        "original_name": {"type": "string"},
                        "relative_path": {"type": "string"},
                        "sha256": {"type": "string"},
                    },
                },
                "ScanCheckResponse": {
                    "type": "object",
                    "properties": {
                        "path_in_seafile": {"type": "string"},
                        "changed": {"type": "boolean"},
                        "has_pdf": {"type": "boolean"},
                        "pdf_name": {"type": "string", "nullable": True},
                        "last_sha256": {"type": "string", "nullable": True},
                    },
                },
                "ScanRunResponse": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "integer"},
                        "source": {"type": "string"},
                    },
                },
                "ScanSubmitResponse": {
                    "type": "object",
                    "properties": {
                        "path_in_seafile": {"type": "string"},
                        "status": {"type": "string"},
                        "action": {"type": "string"},
                        "pdf_name": {"type": "string", "nullable": True},
                        "version_num": {"type": "integer", "nullable": True},
                    },
                },
            },
        },
    }
