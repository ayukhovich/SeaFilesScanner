import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# rest/openapi.py не зависит от Flask, но пакет rest при импорте тянет приложение.
# Загружаем файл напрямую, чтобы генератор работал без установленных зависимостей REST.
_spec = importlib.util.spec_from_file_location(
    "rest_openapi_standalone", ROOT / "rest" / "openapi.py"
)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
build_openapi_spec = _module.build_openapi_spec


def to_camel(s: str) -> str:
    parts = [p for p in s.replace("{", "").replace("}", "").replace("-", "_").split("_") if p]
    if not parts:
        return s
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


OPERATION_IDS: dict[tuple[str, str], str] = {
    ("post", "/api/auth/login"): "login",
    ("post", "/api/auth/logout"): "logout",
    ("get", "/api/auth/me"): "me",
    ("get", "/api/health"): "getHealth",
    ("get", "/api/tg-users"): "getTgUsers",
    ("post", "/api/tg-users"): "addTgUser",
    ("get", "/api/notifications/pending"): "getNotificationsPending",
    ("post", "/api/notifications/ack"): "ackNotifications",
    ("get", "/api/stats"): "getStats",
    ("get", "/api/processed"): "getProcessed",
    ("get", "/api/deleted"): "getDeleted",
    ("get", "/api/processed/{file_id}"): "getProcessedDetail",
    ("get", "/api/processed/{file_id}/sources"): "getProcessedSources",
    ("get", "/api/processed/{file_id}/download"): "downloadProcessed",
    ("get", "/api/search"): "search",
    ("get", "/api/sources"): "getSources",
    ("get", "/api/sources/{source_id}"): "getSource",
    ("get", "/api/sources/{source_id}/versions"): "getSourceVersions",
    ("get", "/api/sources/{source_id}/pdf-exists"): "getSourcePdfExists",
    ("get", "/api/sources/{source_id}/download"): "downloadSource",
    ("get", "/api/sources/{source_id}/pdf"): "downloadSourcePdf",
    ("get", "/api/sources/diff/pdf"): "getSourcePdfDiff",
    ("get", "/api/scans/status"): "getScanStatus",
    ("post", "/api/scans/force"): "forceScan",
    ("post", "/api/scans/force/clear"): "clearForceScan",
    ("get", "/api/scans/days"): "getScanDays",

    ("get", "/api/scans/days/{day}"): "getScanDay",
    ("get", "/api/scans/days/{day}/runs"): "getScanDayRuns",
    ("get", "/api/scans/runs/{run_id}"): "getScanRun",
    ("get", "/api/scans/runs/{run_id}/files"): "getScanRunFiles",
    ("get", "/api/scans/files/{file_id}"): "getScanFile",
    ("get", "/api/scans/files/{file_id}/open"): "openScanFile",
    ("get", "/api/scans/files/{file_id}/pdf"): "downloadScanFilePdf",
    ("get", "/api/scans/files/{file_id}/versions"): "getScanFileVersions",
    ("post", "/api/email/processed/{file_id}"): "emailProcessed",
    ("post", "/api/email/source/{source_id}"): "emailSource",
    ("post", "/api/email/source/{source_id}/all"): "emailSourceAll",
    ("get", "/api/reports/periodic"): "getReportPeriodic",
    ("get", "/api/reports/morning"): "getReportMorning",
    ("get", "/api/reports/evening"): "getReportEvening",
    ("post", "/api/reports/email-test"): "sendReportEmailTest",
    ("post", "/api/reports/hourly-email"): "sendReportHourlyEmail",
    ("get", "/api/settings"): "getAppSettings",
    ("put", "/api/settings"): "updateAppSettings",
    ("get", "/api/settings/scan-decision"): "getScanDecision",
    ("get", "/api/email-templates"): "getEmailTemplates",
    ("put", "/api/email-templates"): "updateEmailTemplates",
    ("get", "/api/logs/email"): "getEmailLogs",
    ("get", "/api/logs/settings"): "getSettingsLogs",
    ("get", "/api/logs/bot"): "getBotLogs",
    ("post", "/api/logs/bot"): "addBotLog",

    ("get", "/api/seafile/libraries"): "getSeafileLibraries",
    ("get", "/api/seafile/libraries/{repo_id}/dir"): "getSeafileDir",
    ("get", "/api/seafile/libraries/{repo_id}/history"): "getSeafileHistory",
    ("get", "/api/seafile/download"): "downloadSeafileFile",
    ("post", "/api/import/run"): "runImport",
    ("get", "/api/import/stats"): "getImportStats",
    ("post", "/api/seafile/webhook"): "postSeafileWebhook",
    ("post", "/api/scan/runs"): "startScanRun",
    ("post", "/api/scan/runs/{run_id}/finish"): "finishScanRun",
    ("post", "/api/scan/runs/{run_id}/heartbeat"): "heartbeatScanRun",
    ("post", "/api/scan/check"): "checkScan",
    ("post", "/api/scan/submit"): "submitScan",
}


def main() -> None:
    spec = build_openapi_spec()
    # Ensure diff endpoint exists for Orval (present in implementation).
    paths = spec.setdefault("paths", {})
    diff_path = "/api/sources/diff/pdf"
    if diff_path not in paths:
        paths[diff_path] = {
            "get": {
                "tags": ["Sources"],
                "summary": "Get visual PDF diff for two source versions",
                "parameters": [
                    {"name": "left", "in": "query", "required": True, "schema": {"type": "integer"}, "description": "Left source id"},
                    {"name": "right", "in": "query", "required": True, "schema": {"type": "integer"}, "description": "Right source id"},
                ],
                "responses": {
                    "200": {"description": "PDF", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
                    "401": {"description": "Unauthorized"},
                },
                "security": [{"bearerAuth": []}, {"apiToken": []}],
            }
        }

    for path, methods in paths.items():
        for method, op in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            op["operationId"] = OPERATION_IDS.get((method.lower(), path), op.get("operationId") or f"{method.lower()}_{to_camel(path.strip('/').replace('/','_'))}")

    out = Path(__file__).resolve().parent / "openapi.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out} ({len(paths)} paths)")


if __name__ == "__main__":
    main()
