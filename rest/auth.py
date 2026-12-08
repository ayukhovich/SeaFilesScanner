"""Проверка статического токена и временных REST-сессий."""
import hmac
import secrets
import threading
import time
from functools import wraps

from flask import jsonify, request

from settings import settings

# Сессии хранятся в памяти: после перезапуска REST их нужно получать заново.
_sessions: dict[str, float] = {}
_sessions_lock = threading.Lock()


def _provided_token() -> str | None:
    """Ищет токен в заголовках, а для GET — ещё и в query string."""
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()

    header_token = request.headers.get("X-API-Token")
    if header_token:
        return header_token.strip()

    query_token = request.args.get("token")
    if query_token and request.method == "GET":
        return query_token.strip()
    return None


def request_token() -> str | None:
    """Публичный доступ к токену текущего запроса (для logout)."""
    return _provided_token()


def session_ttl_seconds() -> int:
    """TTL сессии в секундах, минимум одна минута."""
    return max(1, settings.rest_api_session_ttl_minutes) * 60


def issue_session_token() -> tuple[str, int]:
    """Создаёт случайный токен сессии и возвращает его вместе с TTL."""
    token = secrets.token_urlsafe(32)
    ttl = session_ttl_seconds()
    with _sessions_lock:
        _sessions[token] = time.monotonic() + ttl
    return token, ttl


def revoke_session_token(token: str | None) -> None:
    """Удаляет сессию из памяти (статический токен это не затрагивает)."""
    if not token:
        return
    with _sessions_lock:
        _sessions.pop(token, None)


def _session_valid(token: str) -> bool:
    """Проверяет сессию и попутно убирает истёкшую запись."""
    if not token:
        return False
    now = time.monotonic()
    with _sessions_lock:
        expires = _sessions.get(token)
        if expires is None:
            return False
        if expires <= now:
            _sessions.pop(token, None)
            return False
        return True


def tokens_equal(provided: str, expected: str) -> bool:
    """Сравнение без раннего выхода, чтобы не раскрывать префикс токена."""
    return hmac.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    )


def is_valid_token(token: str | None) -> bool:
    """Пускает по статическому REST_API_TOKEN или по живой сессии."""
    provided = token or ""
    expected = settings.rest_api_token or ""
    if expected and tokens_equal(provided, expected):
        return True
    return _session_valid(provided)


def require_auth(view):
    """Декоратор маршрута: возвращает 401 без валидного токена."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        """Проверяет токен и вызывает исходный обработчик."""
        if not is_valid_token(_provided_token()):
            return jsonify({"error": "unauthorized"}), 401
        return view(*args, **kwargs)

    return wrapper
