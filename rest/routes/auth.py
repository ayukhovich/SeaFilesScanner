"""Логин/логаут и выдача короткоживущих REST-сессий."""
from flask import Blueprint, jsonify, request

from rest.auth import (
    issue_session_token,
    request_token,
    require_auth,
    revoke_session_token,
    tokens_equal,
)
from settings import settings

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _expected_credentials() -> tuple[str, str]:
    """Берёт отдельные REST-креды или откатывается к web UI."""
    return (
        settings.rest_api_user or settings.web_ui_user,
        settings.rest_api_password or settings.web_ui_password,
    )


@bp.post("/login")
def login():
    """Проверяет креды и возвращает Bearer-токен сессии."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid JSON"}), 400

    username = str(payload.get("username") or "")
    password = str(payload.get("password") or "")
    expected_user, expected_password = _expected_credentials()
    if not expected_user or not expected_password:
        return jsonify({"error": "login is not configured"}), 503

    # Сравнение с постоянным временем не даёт утечь длине совпавшего префикса.
    user_ok = tokens_equal(username, expected_user)
    password_ok = tokens_equal(password, expected_password)
    if not (user_ok and password_ok):
        return jsonify({"error": "invalid credentials"}), 401

    token, ttl = issue_session_token()
    return jsonify(
        {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": ttl,
        }
    )


@bp.post("/logout")
@require_auth
def logout():
    """Отзывает текущую сессию; статический REST_API_TOKEN не отзывается."""
    revoke_session_token(request_token())
    return jsonify({"ok": True})


@bp.get("/me")
@require_auth
def me():
    """Проверка, что переданный токен ещё действителен."""
    return jsonify({"authenticated": True})
