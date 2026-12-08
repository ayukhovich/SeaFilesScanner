"""Email, отчёты, прокси Seafile, импорт и webhook."""
import json
import logging
import tempfile
from pathlib import Path

from flask import Blueprint, after_this_request, jsonify, request, send_file

from core import repo
from core.services import seafile
from core.services.email import send_processed_file, send_source_version
from core.services.importer import get_test_stats, run_test_conversion
from core.services.reports import (
    build_daily_report_html,
    build_periodic_report_html,
    send_daily_email_report,
    send_hourly_email_report,
)
from core.services.webhook import process_webhook_data
from rest.auth import is_valid_token, require_auth
from settings import settings

bp = Blueprint("actions", __name__, url_prefix="/api")
logger = logging.getLogger(__name__)


def _mail_type_from_request() -> str:
    """Планировщик вызывает без тела; UI помечает ручные отправки manual=true."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        # Клиент может отправить JSON без Content-Type — разберём тело сами.
        raw = request.get_data(as_text=True)
        if raw:
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
    if isinstance(payload, dict) and (
        payload.get("manual") is True or payload.get("mail_type") == "unscheduled"
    ):
        return "unscheduled"
    return "planned"


@bp.post("/email/processed/<int:file_id>")
@require_auth
def email_processed(file_id: int):
    """Отправляет PDF обработанного файла получателям из настроек."""
    row = repo.get_processed_by_id(file_id)
    if not row:
        return jsonify({"error": "Запись не найдена"}), 404
    ok, error = send_processed_file(row)
    payload = {"ok": ok}
    if not ok and error:
        payload["error"] = error
    return jsonify(payload), (200 if ok else 502)


@bp.post("/email/source/<int:source_id>")
@require_auth
def email_source(source_id: int):
    """Отправляет одну версию исходника."""
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "Версия исходного файла не найдена"}), 404
    ok, error = send_source_version(row)
    payload = {"ok": ok}
    if not ok and error:
        payload["error"] = error
    return jsonify(payload), (200 if ok else 502)


@bp.post("/email/source/<int:source_id>/all")
@require_auth
def email_source_all(source_id: int):
    """Отправляет все версии файла в хронологическом порядке."""
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "Версия исходного файла не найдена"}), 404
    versions = repo.get_source_versions_for_path(row.get("path_in_seafile"))
    sent = 0
    errors = []
    for version in reversed(versions):
        ok, error = send_source_version(version)
        if ok:
            sent += 1
        elif error:
            errors.append(error)
    payload = {"ok": sent == len(versions), "sent": sent, "total": len(versions)}
    if errors:
        payload["error"] = errors[0]
    return jsonify(payload)


@bp.get("/reports/periodic")
@require_auth
def report_periodic():
    """HTML периодического отчёта для бота и UI."""
    return jsonify({"html": build_periodic_report_html()})


@bp.get("/reports/morning")
@require_auth
def report_morning():
    """HTML утреннего отчёта."""
    return jsonify({"html": build_daily_report_html(is_morning=True)})


@bp.get("/reports/evening")
@require_auth
def report_evening():
    """HTML вечернего отчёта."""
    return jsonify({"html": build_daily_report_html(is_morning=False)})


@bp.post("/reports/email-test")
@require_auth
def report_email_test():
    """Ручной запуск ежедневного email-отчёта."""
    ok = send_daily_email_report(mail_type=_mail_type_from_request())
    return jsonify({"ok": ok}), (200 if ok else 502)


@bp.post("/reports/hourly-email")
@require_auth
def report_hourly_email():
    """Отправляет email по добавленным/изменённым файлам по расписанию БД."""
    ok, sent, error = send_hourly_email_report(mail_type=_mail_type_from_request())
    payload = {"ok": ok, "sent": sent}
    if error:
        payload["error"] = error
    return jsonify(payload), (200 if ok else 502)


@bp.get("/seafile/libraries")
@require_auth
def seafile_libraries():
    """Список библиотек Seafile (прокси, без доступа воркеров к Seafile)."""
    return jsonify({"items": seafile.get_libraries()})


@bp.get("/seafile/libraries/<repo_id>/dir")
@require_auth
def seafile_dir(repo_id: str):
    """Содержимое каталога библиотеки."""
    path = request.args.get("path", "/")
    return jsonify({"repo_id": repo_id, "path": path, "items": seafile.list_dir(repo_id, path)})


@bp.get("/seafile/libraries/<repo_id>/history")
@require_auth
def seafile_history(repo_id: str):
    """История коммитов конкретного файла."""
    path = request.args.get("path", "")
    if not path:
        return jsonify({"error": "path is required"}), 400
    return jsonify({"items": seafile.get_file_history(repo_id, path)})


@bp.get("/seafile/download")
@require_auth
def seafile_download():
    """Скачивает файл из Seafile через временный файл и отдаёт клиенту."""
    repo_id = request.args.get("repo_id", "")
    path = request.args.get("path", "")
    commit_id = request.args.get("commit_id") or None
    if not repo_id or not path:
        return jsonify({"error": "repo_id and path are required"}), 400

    # Временный файл лежит в download_dir и удаляется после ответа.
    suffix = Path(path).suffix
    handle = tempfile.NamedTemporaryFile(
        delete=False, dir=settings.download_dir, suffix=suffix
    )
    handle.close()
    target = Path(handle.name)
    if not seafile.download_file(repo_id, path, target, commit_id):
        target.unlink(missing_ok=True)
        return jsonify({"error": "download failed"}), 502

    @after_this_request
    def cleanup(response):
        """Удаляет временный файл после отправки ответа."""
        try:
            target.unlink(missing_ok=True)
        except Exception:
            pass
        return response

    return send_file(
        target,
        download_name=Path(path).name,
        as_attachment=True,
        conditional=True,
    )


@bp.post("/import/run")
@require_auth
def import_run():
    """Запускает пакетный импорт input_folder (офлайн/локальный режим)."""
    stats = run_test_conversion(source="rest")
    return jsonify({"ok": True, "stats": stats})


@bp.get("/import/stats")
@require_auth
def import_stats():
    """Последние записи журнала импорта с ограничением limit."""
    limit = request.args.get("limit", 50)
    try:
        limit = max(1, min(int(limit), 500))
    except ValueError:
        limit = 50
    rows = get_test_stats(limit)
    return jsonify({"count": len(rows), "items": rows})


@bp.post("/seafile/webhook")
def seafile_webhook():
    """Принимает события Seafile; токен можно передать в query или заголовке."""
    provided = request.args.get("token") or ""
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        provided = auth[7:].strip()
    provided = request.headers.get("X-API-Token") or provided
    if not is_valid_token(provided):
        return jsonify({"error": "unauthorized"}), 401

    data = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "invalid JSON"}), 400
    try:
        summary = process_webhook_data(data)
    except Exception as exc:
        logger.exception("Webhook processing failed")
        return jsonify({"error": str(exc)}), 500
    return jsonify({"status": "ok", **summary})
