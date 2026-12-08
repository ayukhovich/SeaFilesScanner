import logging
import requests
from settings import settings

logger = logging.getLogger(__name__)
_token: str | None = settings.seafile_token


def _load_cache() -> str | None:
    try:
        if settings.seafile_token_cache_file.exists():
            return settings.seafile_token_cache_file.read_text().strip() or None
    except Exception as e:
        logger.warning(f"Ошибка чтения кэша токена: {e}")
    return None


def _save_cache(token: str) -> None:
    try:
        settings.seafile_token_cache_file.write_text(token)
        settings.seafile_token_cache_file.chmod(0o600)
    except Exception as e:
        logger.warning(f"Ошибка записи кэша токена: {e}")


def _request_new_token() -> str | None:
    if not (settings.seafile_username and settings.seafile_password):
        return None
    try:
        resp = requests.post(
            f"{settings.seafile_url}/api2/auth-token/",
            data={
                "username": settings.seafile_username,
                "password": settings.seafile_password,
            },
            timeout=settings.seafile_timeout,
        )
        resp.raise_for_status()
        token = resp.json().get("token")
        if token:
            logger.info("✅ Получен новый токен Seafile")
            _save_cache(token)
            return token
    except Exception as e:
        logger.error(f"Ошибка получения токена: {e}")
    return None


def get_token() -> str | None:
    global _token
    if _token:
        return _token
    cached = _load_cache()
    if cached:
        _token = cached
        return _token
    _token = _request_new_token()
    return _token


def refresh_token() -> str | None:
    global _token
    _token = None
    try:
        settings.seafile_token_cache_file.unlink(missing_ok=True)
    except Exception:
        pass
    return get_token()