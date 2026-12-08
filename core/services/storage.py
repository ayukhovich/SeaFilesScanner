"""Работа с локальными путями, размерами и временем для REST/сервисов."""
import logging
import posixpath
from datetime import datetime, timezone
from pathlib import Path

from settings import resolve_local_path  # реэкспорт для сервисов

logger = logging.getLogger(__name__)


def existing_path(value) -> Path | None:
    """Возвращает существующий локальный путь или None (без логирования)."""
    if not value:
        return None
    path = resolve_local_path(value)
    return path if path and path.exists() else None


def missing_file_message(
    kind: str,
    *,
    local_path=None,
    name: str | None = None,
    path_in_seafile: str | None = None,
    record_id=None,
) -> str:
    """Фиксирует отсутствие файла в логе и возвращает понятное сообщение."""
    resolved = resolve_local_path(local_path) or local_path
    logger.error(
        "Файл не найден на диске: kind=%s id=%s name=%r path_in_seafile=%r local_path=%r",
        kind,
        record_id,
        name,
        path_in_seafile,
        str(resolved) if resolved else "",
    )
    label = name or path_in_seafile
    if not label and record_id is not None:
        label = f"запись #{record_id}"
    suffix = (
        " Файл отсутствует в папке загрузок или был удалён."
    )
    if label:
        return f"{kind} не найден на диске: {label}.{suffix}"
    return f"{kind} не найден на диске.{suffix}"


def folder_of(path_in_seafile: str | None) -> str:
    """Возвращает POSIX-каталог файла; корень всегда '/'."""
    if not path_in_seafile:
        return "/"
    folder = posixpath.dirname(str(path_in_seafile).replace("\\", "/"))
    return "/" if folder in (".", "") else folder


def human_size(size) -> str:
    """Форматирует размер в B/KB/MB/GB/TB для отчётов и UI."""
    if not size:
        return "0 B"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def to_local_datetime(value) -> str:
    """SQLite CURRENT_TIMESTAMP (UTC) -> local 'YYYY-MM-DD HH:MM:SS'."""
    if not value:
        return ""
    text = str(value)[:19].replace("T", " ")
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text


def in_folder(path_in_seafile: str | None, folder: str | None) -> bool:
    """Проверяет, входит ли файл в выбранный каталог (включая подкаталоги)."""
    if not folder:
        return True
    current = folder_of(path_in_seafile)
    if current == folder:
        return True
    return folder != "/" and current.startswith(folder.rstrip("/") + "/")
