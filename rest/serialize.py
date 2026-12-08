"""Общие преобразователи строк БД в JSON-ответы REST."""
from core.services.storage import human_size, to_local_datetime


def processed_json(row: dict) -> dict:
    """Добавляет к processed_files локальное время и ссылки на файлы."""
    data = dict(row)
    data["added_at"] = to_local_datetime(data.get("created_at"))
    data["has_source"] = bool(data.get("source_id"))
    data["pdf_url"] = f"/api/processed/{data['id']}/download"
    return data


def deleted_json(row: dict) -> dict:
    """Добавляет локальное время удаления."""
    data = dict(row)
    data["deleted_local"] = to_local_datetime(data.get("deleted_at"))
    return data


def source_json(row: dict, has_pdf: bool = False) -> dict:
    """Добавляет читаемые размеры, короткий хэш и ссылки на скачивание."""
    data = dict(row)
    data["created_local"] = to_local_datetime(data.get("created_at"))
    data["file_created_local"] = (
        str(data["file_created_at"])[:19].replace("T", " ")
        if data.get("file_created_at")
        else data["created_local"]
    )
    data["file_size_h"] = human_size(data.get("file_size"))
    data["sha256_short"] = (data.get("sha256") or "")[:16]
    data["has_pdf"] = has_pdf
    data["source_url"] = f"/api/sources/{data['id']}/download"
    data["pdf_url"] = (
        f"/api/sources/{data['id']}/pdf" if has_pdf else None
    )
    return data


def scan_day_json(row: dict) -> dict:
    """Локализует границы дня сканирования."""
    data = dict(row)
    data["first_at"] = to_local_datetime(data.get("first_at"))
    data["last_at"] = to_local_datetime(data.get("last_at"))
    return data


def scan_run_json(row: dict) -> dict:
    """Локализует время запуска/завершения scan-run."""
    data = dict(row)
    data["started_at"] = to_local_datetime(data.get("started_at"))
    data["finished_at"] = to_local_datetime(data.get("finished_at"))
    return data


def scan_file_json(row: dict) -> dict:
    """Локализует время файла и отмечает наличие PDF."""
    data = dict(row)
    data["created_at"] = to_local_datetime(data.get("created_at"))
    data["started_at"] = to_local_datetime(data.get("started_at"))
    data["has_pdf"] = bool(data.get("pdf_name"))
    return data
