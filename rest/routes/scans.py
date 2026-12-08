"""История сканирований: дни, запуски, файлы и версии."""
from datetime import date

from flask import Blueprint, jsonify, request, send_file

from core import repo
from core.db import expire_stale_scan_runs
from core.services import app_settings, schedule
from core.services.storage import existing_path, missing_file_message
from rest.auth import require_auth
from rest.serialize import (
    scan_day_json,
    scan_file_json,
    scan_run_json,
    source_json,
)

bp = Blueprint("scans", __name__, url_prefix="/api/scans")


def _int_arg(name: str, default: int, minimum: int = 0, maximum: int = 1000) -> int:
    """Безопасно читает int-параметр и зажимает его в диапазон."""
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        return default
    return max(minimum, min(value, maximum))


def _day_arg(name: str) -> str | None:
    """Принимает только корректную дату ISO YYYY-MM-DD."""
    raw = request.args.get(name)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


_DAY_FILE_STATUSES = {
    "added", "changed", "converted", "success", "copied", "skipped", "failed"
}
_DAY_FILE_SORT_FIELDS = {
    "run_id", "started_at", "original_name", "action", "status"
}


def _day_file_status(raw: str | None) -> str | None:
    """Оставляет только известные статусы, разрешая список через запятую."""
    if not raw:
        return None
    values = [part.strip() for part in raw.split(",")]
    valid = [value for value in values if value in _DAY_FILE_STATUSES]
    return ",".join(valid) or None


@bp.get("/status")
@require_auth
def scan_status():
    """Текущее состояние сканирования: последний запуск, расписание и воркер."""
    # Заодно закрываем запуски, чей worker пропал без finish (не чаще раза
    # в минуту), иначе история показывает вечный статус running.
    expire_stale_scan_runs()
    last = repo.get_last_scan_run()
    active = repo.get_active_scan_run()
    last_run = scan_run_json(last) if last else None
    active_run = scan_run_json(active) if active else None
    decision = schedule.scan_decision(app_settings.get_effective())

    progress = None
    if active is not None:
        processed = repo.count_scan_files_for_run(active["id"])
        total = int(active.get("total") or 0)
        percent = None
        if total > 0:
            percent = max(0, min(100, int(round(processed * 100 / total))))
        progress = {
            "processed": processed,
            "total": total or None,
            "percent": percent,
        }

    return jsonify(
        {
            "running": active is not None,
            "active_run": active_run,
            "active_run_id": active_run["id"] if active_run else None,
            "progress": progress,
            "last_run": last_run,
            "last_scan_at": (
                (last_run or {}).get("finished_at")
                or (last_run or {}).get("started_at")
            ),
            "force_requested": app_settings.is_force_scan_requested(),
            "allowed": decision["allowed"],
            "reason": decision["reason"],
            "now": decision["now"],
            "next_run_at": decision["next_run_at"],
            "wait_seconds": decision["wait_seconds"],
        }
    )


@bp.post("/force")
@require_auth
def force_scan():
    """Запрашивает внеочередной запуск; воркер подхватит запрос при опросе."""
    active = repo.get_active_scan_run()
    if active is None:
        app_settings.request_force_scan()
    return jsonify(
        {
            "ok": True,
            "queued": active is None,
            "running": active is not None,
        }
    )


@bp.post("/force/clear")
@require_auth
def clear_force_scan():
    """Снимает флаг принудительного запуска после старта сканирования."""
    app_settings.clear_force_scan()
    return jsonify({"ok": True})


def _pdf_for_scan_file(row: dict):
    """Сначала ищет PDF по имени из scan-записи, затем по пути."""
    return repo.find_processed_pdf(
        row.get("path_in_seafile"), file_name=row.get("pdf_name")
    ) or repo.find_processed_pdf(row.get("path_in_seafile"))


@bp.get("/days")
@require_auth
def scan_days():
    """Список дней, в которые были запуски сканирования."""
    limit = _int_arg("limit", 30, 1, 100)
    offset = _int_arg("offset", 0)
    return jsonify(
        {
            "total": repo.count_scan_days(),
            "limit": limit,
            "offset": offset,
            "items": [
                scan_day_json(row) for row in repo.get_scan_days(limit, offset)
            ],
        }
    )


@bp.get("/days/<day>")
@require_auth
def scan_day(day: str):
    """Сводка за день, запуски и файлы с фильтром, поиском и сортировкой."""
    try:
        day_s = date.fromisoformat(day).isoformat()
    except ValueError:
        return jsonify({"error": "invalid day, expected YYYY-MM-DD"}), 400

    summary = repo.get_scan_day_summary(day_s)
    if not summary:
        return jsonify({"error": "no scans for this day"}), 404

    run_limit = _int_arg("run_limit", 50, 1, 100)
    run_offset = _int_arg("run_offset", 0)
    file_limit = _int_arg("file_limit", 50, 1, 200)
    file_offset = _int_arg("file_offset", 0)
    status = _day_file_status(request.args.get("status"))
    search = (request.args.get("search") or "").strip() or None
    sort_by = request.args.get("sort_by") or None
    if sort_by not in _DAY_FILE_SORT_FIELDS:
        sort_by = None
    sort_order = (request.args.get("sort_order") or "").lower()
    if sort_order not in ("asc", "desc"):
        sort_order = "desc" if sort_by else None

    return jsonify(
        {
            "day": day_s,
            "summary": scan_day_json(summary),
            "runs": [
                scan_run_json(row)
                for row in repo.get_scan_runs_for_day(
                    day_s, run_limit, run_offset
                )
            ],
            "files": {
                "total": repo.count_scan_files_for_day(
                    day_s, status=status, search=search
                ),
                "limit": file_limit,
                "offset": file_offset,
                "items": [
                    scan_file_json(row)
                    for row in repo.get_scan_files_for_day(
                        day_s,
                        file_limit,
                        file_offset,
                        status=status,
                        search=search,
                        sort_by=sort_by,
                        sort_order=sort_order,
                    )
                ],
            },
        }
    )


@bp.get("/days/<day>/runs")
@require_auth
def scan_day_runs(day: str):
    """Запуски за день: новые файлы, новые версии и переконвертации."""
    try:
        day_s = date.fromisoformat(day).isoformat()
    except ValueError:
        return jsonify({"error": "invalid day, expected YYYY-MM-DD"}), 400

    limit = _int_arg("limit", 50, 1, 100)
    offset = _int_arg("offset", 0)
    file_limit = _int_arg("file_limit", 100, 1, 200)
    items = []
    for row in repo.get_scan_runs_for_day(day_s, limit, offset):
        item = scan_run_json(row)
        # Внутренний лимит выше публичного: он нужен только для корректных
        # счётчиков, в ответ попадает не больше file_limit файлов каждой группы.
        files = repo.get_scan_files_for_run(row["id"], limit=1000)
        added = [scan_file_json(f) for f in files if f.get("action") == "add"]
        changed = [scan_file_json(f) for f in files if f.get("action") == "edit"]
        converted = [scan_file_json(f) for f in files if f.get("action") == "convert"]
        item.update(
            added_count=int(row.get("added") or len(added)),
            changed_count=int(row.get("changed") or len(changed)),
            converted_count=int(row.get("converted") or len(converted)),
            added_files=added[:file_limit],
            changed_files=changed[:file_limit],
            converted_files=converted[:file_limit],
        )
        items.append(item)

    return jsonify(
        {
            "day": day_s,
            "total": repo.count_scan_runs_for_day(day_s),
            "limit": limit,
            "offset": offset,
            "file_limit": file_limit,
            "items": items,
        }
    )


@bp.get("/runs/<int:run_id>")
@require_auth
def scan_run(run_id: int):
    """Детали запуска вместе с его файлами."""
    row = repo.get_scan_run_by_id(run_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    limit = _int_arg("file_limit", 100, 1, 200)
    offset = _int_arg("file_offset", 0)
    return jsonify(
        {
            "run": scan_run_json(row),
            "files": {
                "total": repo.count_scan_files_for_run(run_id),
                "limit": limit,
                "offset": offset,
                "items": [
                    scan_file_json(item)
                    for item in repo.get_scan_files_for_run(run_id, limit, offset)
                ],
            },
        }
    )


@bp.get("/runs/<int:run_id>/files")
@require_auth
def scan_run_files(run_id: int):
    """Постраничный список файлов запуска."""
    if not repo.get_scan_run_by_id(run_id):
        return jsonify({"error": "not found"}), 404
    limit = _int_arg("limit", 100, 1, 200)
    offset = _int_arg("offset", 0)
    return jsonify(
        {
            "total": repo.count_scan_files_for_run(run_id),
            "limit": limit,
            "offset": offset,
            "items": [
                scan_file_json(item)
                for item in repo.get_scan_files_for_run(run_id, limit, offset)
            ],
        }
    )


@bp.get("/files/<int:file_id>")
@require_auth
def scan_file(file_id: int):
    """Карточка файла сканирования и ссылка на PDF, если он найден."""
    row = repo.get_scan_file_by_id(file_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    pdf = _pdf_for_scan_file(row)
    return jsonify(
        {
            "item": scan_file_json(row),
            "pdf_url": f"/api/processed/{pdf['id']}/download" if pdf else None,
            "pdf_id": pdf["id"] if pdf else None,
        }
    )


@bp.get("/files/<int:file_id>/open")
@require_auth
def scan_file_open(file_id: int):
    """Выбирает, что открыть в UI: готовый PDF или исходник."""
    row = repo.get_scan_file_by_id(file_id)
    if not row:
        return jsonify({"error": "Запись сканирования не найдена"}), 404

    pdf = _pdf_for_scan_file(row)
    if pdf:
        return jsonify(
            {
                "kind": "pdf",
                "id": pdf["id"],
                "url": f"/api/processed/{pdf['id']}/download",
            }
        )

    versions = repo.get_source_versions_for_path(row.get("path_in_seafile"))
    if versions:
        latest = versions[0]
        return jsonify(
            {
                "kind": "source",
                "id": latest["id"],
                "url": f"/api/sources/{latest['id']}/download",
            }
        )
    message = missing_file_message(
        "Файл",
        local_path=row.get("path_in_seafile"),
        name=row.get("original_name"),
        path_in_seafile=row.get("path_in_seafile"),
        record_id=file_id,
    )
    return jsonify({"error": message}), 404


@bp.get("/files/<int:file_id>/pdf")
@require_auth
def scan_file_pdf(file_id: int):
    """Отдаёт PDF для встроенного просмотра."""
    row = repo.get_scan_file_by_id(file_id)
    if not row:
        return jsonify({"error": "Запись сканирования не найдена"}), 404
    pdf = _pdf_for_scan_file(row)
    local = existing_path(pdf.get("local_path")) if pdf else None
    if not local:
        message = missing_file_message(
            "PDF",
            local_path=(pdf or {}).get("local_path"),
            name=(pdf or {}).get("file_name") or row.get("original_name"),
            path_in_seafile=row.get("path_in_seafile"),
            record_id=file_id,
        )
        return jsonify({"error": message}), 404
    return send_file(
        local,
        mimetype="application/pdf",
        download_name=pdf.get("file_name") or local.name,
        as_attachment=False,
        conditional=True,
    )


@bp.get("/files/<int:file_id>/versions")
@require_auth
def scan_file_versions(file_id: int):
    """Versions of source file with per-version PDF links."""
    row = repo.get_scan_file_by_id(file_id)
    if not row:
        return jsonify({"error": "not found"}), 404

    pdf = _pdf_for_scan_file(row)
    versions = repo.get_source_versions_for_path(row.get("path_in_seafile"))
    items = []
    for version in versions:
        version_pdf = repo.get_processed_pdf_for_source(version)
        data = source_json(version, version_pdf is not None)
        data["pdf_id"] = version_pdf["id"] if version_pdf else None
        items.append(data)

    return jsonify(
        {
            "file_id": file_id,
            "original_name": row.get("original_name"),
            "path_in_seafile": row.get("path_in_seafile"),
            "pdf_id": pdf["id"] if pdf else None,
            "pdf_url": f"/api/processed/{pdf['id']}/download" if pdf else None,
            "items": items,
        }
    )
