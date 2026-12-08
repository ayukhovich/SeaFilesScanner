"""REST-настройки расписания и email-отчётов, сохраняемые в БД."""
from datetime import datetime

from flask import Blueprint, jsonify, request

from core import repo
from core.services import app_settings, email_templates, schedule
from rest.auth import require_auth

bp = Blueprint("settings", __name__, url_prefix="/api")


def _change_source() -> str:
    """Откуда пришло изменение: IP клиента (через BFF) или 'api'."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    source = forwarded.split(",")[0].strip() if forwarded else request.remote_addr
    return (source or "api")[:200]


@bp.get("/settings")
@require_auth
def get_settings():
    """Возвращает действующие рабочие настройки."""
    return jsonify(app_settings.get_effective())


@bp.put("/settings")
@require_auth
def update_settings():
    """Сохраняет рабочие настройки; изменения видны воркерам без перезапуска."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid JSON"}), 400
    try:
        result = app_settings.save(payload, source=_change_source())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@bp.get("/settings/scan-decision")
@require_auth
def scan_decision():
    """Сообщает воркеру, нужно ли сканировать сейчас и когда следующий запуск."""
    at = request.args.get("at")
    now = None
    if at:
        try:
            now = datetime.fromisoformat(at)
        except ValueError:
            return jsonify({"error": "at must be an ISO datetime"}), 400
    values = app_settings.get_effective()
    decision = schedule.scan_decision(values, now)
    active = repo.get_active_scan_run()
    force = app_settings.is_force_scan_requested() and active is None
    if force:
        decision["allowed"] = True
        decision["reason"] = "forced"
    decision["running"] = active is not None
    decision["active_run_id"] = active["id"] if active else None
    decision["force"] = force
    return jsonify(decision)


@bp.get("/email-templates")
@require_auth
def get_email_templates():
    """Возвращает шаблоны тем и тел email-отчётов."""
    return jsonify(email_templates.get_all())


@bp.put("/email-templates")
@require_auth
def update_email_templates():
    """Сохраняет шаблоны тем и тел email-отчётов."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid JSON"}), 400
    try:
        result = email_templates.save(payload, source=_change_source())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)
