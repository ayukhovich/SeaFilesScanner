"""Авторизация и API-клиент Seafile; используется только на сервере REST."""
import logging
from pathlib import Path

import requests

from settings import settings

logger = logging.getLogger(__name__)
# Токен кэшируется в памяти процесса и в файле, чтобы не логиниться на каждый запрос.
_token: str | None = settings.seafile_token


def _load_cache() -> str | None:
    """Читает токен из файла; ошибки чтения не должны ломать приложение."""
    try:
        if settings.seafile_token_cache_file.exists():
            return settings.seafile_token_cache_file.read_text().strip() or None
    except Exception as exc:
        logger.warning("Token cache read failed: %s", exc)
    return None


def _save_cache(token: str) -> None:
    """Сохраняет токен с ограниченными правами доступа (где поддерживается)."""
    try:
        settings.seafile_token_cache_file.write_text(token)
        settings.seafile_token_cache_file.chmod(0o600)
    except Exception as exc:
        logger.warning("Token cache write failed: %s", exc)


def _request_new_token() -> str | None:
    """Получает токен по логину/паролю; None, если креды не заданы."""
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
            logger.info("Obtained new Seafile token")
            _save_cache(token)
            return token
    except Exception as exc:
        logger.error("Could not obtain Seafile token: %s", exc)
    return None


def get_token() -> str | None:
    """Возвращает токен из памяти, кэша или запрашивает новый."""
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
    """Сбрасывает кэш и пробует получить токен заново после 401."""
    global _token
    _token = None
    try:
        settings.seafile_token_cache_file.unlink(missing_ok=True)
    except Exception:
        pass
    return get_token()


def _headers() -> dict:
    """Формирует заголовок авторизации Seafile."""
    token = get_token()
    if not token:
        raise RuntimeError("Seafile token is unavailable")
    return {"Authorization": f"Token {token}"}


def _get(url: str, params: dict | None = None, _retry: bool = True):
    """GET к Seafile с однократным обновлением токена при 401."""
    try:
        response = requests.get(
            url,
            headers=_headers(),
            params=params,
            timeout=settings.seafile_timeout,
        )
        if response.status_code == 401 and _retry:
            logger.warning("Seafile 401, refreshing token...")
            if refresh_token():
                return _get(url, params, _retry=False)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.error("Seafile API error: %s | %s", exc, url)
        return None


def get_libraries() -> list:
    """Список библиотек Seafile; при ошибке возвращает пустой список."""
    return _get(f"{settings.seafile_url}/api2/repos/") or []


def list_dir(repo_id: str, path: str = "/") -> list:
    """Содержимое каталога библиотеки."""
    return (
        _get(
            f"{settings.seafile_url}/api2/repos/{repo_id}/dir/",
            params={"p": path},
        )
        or []
    )


def get_file_history(repo_id: str, path: str) -> list:
    """История коммитов файла (используется для версий исходников)."""
    data = _get(
        f"{settings.seafile_url}/api/v2.1/repos/{repo_id}/file/history/",
        params={"p": path},
    )
    return data.get("data", []) if isinstance(data, dict) else []


def download_file(
    repo_id: str,
    path: str,
    local_path: Path,
    commit_id: str | None = None,
    _retry: bool = True,
) -> bool:
    """Скачивает файл потоком; commit_id фиксирует нужную версию."""
    try:
        url = f"{settings.seafile_url}/api2/repos/{repo_id}/file/"
        params = {"p": path, "reuse": 1}
        if commit_id:
            params["commit_id"] = commit_id
        response = requests.get(
            url,
            headers=_headers(),
            params=params,
            stream=True,
            timeout=settings.seafile_timeout,
        )
        if response.status_code == 401 and _retry:
            if refresh_token():
                return download_file(
                    repo_id, path, local_path, commit_id, _retry=False
                )
        response.raise_for_status()
        local_path.parent.mkdir(parents=True, exist_ok=True)
        with open(local_path, "wb") as handle:
            for chunk in response.iter_content(chunk_size=8192):
                handle.write(chunk)
        return True
    except Exception as exc:
        logger.error("Download failed: %s", exc)
        return False
