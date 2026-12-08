import logging
import requests
from pathlib import Path
from settings import settings
from seafile_auth import get_token, refresh_token

logger = logging.getLogger(__name__)


def _headers() -> dict:
    token = get_token()
    if not token:
        raise RuntimeError("Seafile token недоступен")
    return {"Authorization": f"Token {token}"}


def _get(url: str, params: dict | None = None, _retry: bool = True):
    try:
        r = requests.get(url, headers=_headers(), params=params,
                         timeout=settings.seafile_timeout)
        if r.status_code == 401 and _retry:
            logger.warning("Seafile 401, обновляю токен...")
            if refresh_token():
                return _get(url, params, _retry=False)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"Seafile API error: {e} | {url}")
        return None


def get_libraries() -> list:
    return _get(f"{settings.seafile_url}/api2/repos/") or []


def list_dir(repo_id: str, path: str = "/") -> list:
    return _get(f"{settings.seafile_url}/api2/repos/{repo_id}/dir/",
                params={"p": path}) or []


def get_file_history(repo_id: str, path: str) -> list:
    data = _get(f"{settings.seafile_url}/api/v2.1/repos/{repo_id}/file/history/",
                params={"p": path})
    return data.get("data", []) if isinstance(data, dict) else []


def download_file(repo_id: str, path: str, local_path: Path,
                  commit_id: str | None = None, _retry: bool = True) -> bool:
    try:
        url = f"{settings.seafile_url}/api2/repos/{repo_id}/file/"
        params = {"p": path, "reuse": 1}
        if commit_id:
            params["commit_id"] = commit_id
        r = requests.get(url, headers=_headers(), params=params,
                         stream=True, timeout=settings.seafile_timeout)
        if r.status_code == 401 and _retry:
            if refresh_token():
                return download_file(repo_id, path, local_path, commit_id, _retry=False)
        r.raise_for_status()
        with open(local_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        logger.error(f"Download failed: {e}")
        return False