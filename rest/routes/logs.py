"""REST-доступ к журналам почты, настроек и действий Telegram-бота."""
from flask import Blueprint, jsonify, request

from core import repo
from rest.auth import require_auth

bp = Blueprint("logs", __name__, url_prefix="/api")


def _paging() -> tuple[int, int]:
    """Возвращает безопасные limit/offset из query-строки."""
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
    except ValueError:
        limit = 50
    try:
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        offset = 0
    return limit, offset


@bp.get("/logs/email")
@require_auth
def email_logs():
    """Список попыток отправки писем с фильтрами по статусу и причине."""
    limit, offset = _paging()
    status = (request.args.get("status") or "").strip() or None
    reason = (request.args.get("reason") or "").strip() or None
    mail_type = (request.args.get("mail_type") or "").strip() or None
    return jsonify({
        "total": repo.count_email_logs(status=status, reason=reason,
                                       mail_type=mail_type),
        "limit": limit,
        "offset": offset,
        "status": status,
        "reason": reason,
        "mail_type": mail_type,
        "items": repo.list_email_logs(limit, offset, status=status, reason=reason,
                                      mail_type=mail_type),
    })


@bp.get("/logs/settings")
@require_auth
def settings_logs():
    """Список изменений рабочих настроек и шаблонов писем."""
    limit, offset = _paging()
    scope = (request.args.get("scope") or "").strip() or None
    return jsonify({
        "total": repo.count_settings_changes(scope=scope),
        "limit": limit,
        "offset": offset,
        "scope": scope,
        "items": repo.list_settings_changes(limit, offset, scope=scope),
    })


def _chat_id(value) -> int | None:
    """Приводит необязательный chat_id из запроса к int."""
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@bp.get("/logs/bot")
@require_auth
def bot_logs():
    """Список действий Telegram-бота с фильтрами по статусу/действию/чату."""
    limit, offset = _paging()
    status = (request.args.get("status") or "").strip() or None
    action = (request.args.get("action") or "").strip() or None
    chat_id = _chat_id(request.args.get("chat_id"))
    return jsonify({
        "total": repo.count_bot_logs(status=status, action=action, chat_id=chat_id),
        "limit": limit,
        "offset": offset,
        "status": status,
        "action": action,
        "chat_id": chat_id,
        "items": repo.list_bot_logs(
            limit, offset, status=status, action=action, chat_id=chat_id
        ),
    })


@bp.post("/logs/bot")
@require_auth
def add_bot_log():
    """Записывает действие бота; используется только самим ботом через REST."""
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip()
    if not action:
        return jsonify({"error": "action is required"}), 400

    status = str(payload.get("status") or "ok").strip()
    if status not in ("ok", "error", "info"):
        return jsonify({"error": "status must be ok, error or info"}), 400

    raw_chat_id = payload.get("chat_id")
    chat_id = _chat_id(raw_chat_id)
    if raw_chat_id not in (None, "") and chat_id is None:
        return jsonify({"error": "chat_id must be an integer"}), 400

    def clean(key: str) -> str | None:
        value = payload.get(key)
        return str(value)[:4000] if value not in (None, "") else None

    log_id = repo.add_bot_log(
        action=action,
        status=status,
        chat_id=chat_id,
        details=clean("details"),
        error=clean("error"),
    )
    return jsonify({"ok": True, "id": log_id}), 201
