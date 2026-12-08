"""Health, пользователи, статистика, processed/deleted и поиск."""
import logging

from flask import Blueprint, jsonify, request, send_file

from core import repo
from core.services.storage import existing_path, folder_of, in_folder, missing_file_message
from rest.auth import require_auth
from rest.serialize import (
    deleted_json,
    processed_json,
    source_json,
)
from settings import settings

bp = Blueprint("core", __name__, url_prefix="/api")
logger = logging.getLogger(__name__)


def _paging() -> tuple[int, int]:
    """Читает limit/offset и ограничивает их безопасными значениями."""
    try:
        limit = max(1, min(int(request.args.get("limit", 100)), 5000))
    except ValueError:
        limit = 100
    try:
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        offset = 0
    return limit, offset


@bp.get("/health")
@require_auth
def health():
    """Диагностика: пути, LibreOffice и доступность email."""
    return jsonify(
        {
            "status": "ok",
            "db": str(settings.db_path),
            "download_dir": str(settings.download_dir),
            "input_folder": str(settings.input_folder),
            "libreoffice": settings.libreoffice_available(),
            "email_enabled": settings.email_enabled,
        }
    )


@bp.get("/tg-users")
@require_auth
def list_tg_users():
    """Список подписчиков отчётов с датой добавления."""
    users = repo.list_tg_users()
    return jsonify({"total": len(users), "items": users})


@bp.post("/tg-users")
@require_auth
def add_tg_user():
    """Добавляет chat_id в подписчики (идемпотентно)."""
    payload = request.get_json(silent=True) or {}
    chat_id = payload.get("chat_id")
    if chat_id is None:
        return jsonify({"error": "chat_id is required"}), 400
    try:
        chat_id = int(chat_id)
    except (TypeError, ValueError):
        return jsonify({"error": "chat_id must be an integer"}), 400
    repo.add_tg_user(chat_id)
    return jsonify({"ok": True, "chat_id": chat_id}), 201


@bp.get("/notifications/pending")
@require_auth
def notifications_pending():
    """Новые события для периодического Telegram-отчёта."""
    return jsonify(
        {
            "processed": [processed_json(row) for row in repo.get_unnotified_processed()],
            "deleted": [deleted_json(row) for row in repo.get_unnotified_deleted()],
        }
    )


@bp.post("/notifications/ack")
@require_auth
def notifications_ack():
    """Помечает события отправленными после успешного отчёта."""
    payload = request.get_json(silent=True) or {}
    processed = payload.get("processed") or []
    deleted = payload.get("deleted") or []
    try:
        repo.mark_notified("processed_files", [int(value) for value in processed])
        repo.mark_notified("deleted_files", [int(value) for value in deleted])
    except (TypeError, ValueError):
        return jsonify({"error": "ids must be integers"}), 400
    return jsonify({"ok": True})


@bp.get("/stats")
@require_auth
def stats():
    """Данные для вкладок UI: счётчики, папки и строки."""
    tab = request.args.get("tab", "processed")
    if tab not in ("processed", "recent", "deleted", "sources"):
        tab = "processed"
    folder = request.args.get("folder") or None

    counts = repo.get_counts()
    folder_counts = repo.get_folder_counts(tab)
    # 5000 — защитный верхний предел; для больших БД клиенту нужны limit/offset.
    rows = repo.fetch_rows_for_tab(tab, limit=5000)
    if folder:
        rows = [row for row in rows if in_folder(row.get("path_in_seafile"), folder)]

    result = {
        "tab": tab,
        "folder": folder,
        "counts": counts,
        "folders_total": repo.get_folders_total(),
        "folders": [
            {"folder": name, "count": count} for name, count in folder_counts
        ],
    }

    if tab == "sources":
        # Source-строки приходят версиями; UI ожидает группу на каждый файл.
        groups: dict[str, list[dict]] = {}
        for row in rows:
            groups.setdefault(row["path_in_seafile"], []).append(row)

        items = []
        for versions in groups.values():
            latest = versions[0]
            pdf = repo.find_processed_pdf(latest.get("path_in_seafile"))
            items.append(
                {
                    "original_name": latest.get("original_name"),
                    "path_in_seafile": latest.get("path_in_seafile"),
                    "folder": folder_of(latest.get("path_in_seafile")),
                    "versions": [source_json(item, bool(pdf)) for item in versions],
                    "versions_count": len(versions),
                    "latest": source_json(latest, bool(pdf)),
                }
            )
        result["items"] = items
        result["total"] = len(items)
    elif tab == "deleted":
        result["items"] = [deleted_json(row) for row in rows]
        result["total"] = len(rows)
    else:
        result["items"] = [processed_json(row) for row in rows]
        result["total"] = len(rows)

    return jsonify(result)


@bp.get("/processed")
@require_auth
def processed_list():
    """Постраничный список обработанных файлов."""
    limit, offset = _paging()
    folder = request.args.get("folder") or None
    rows = repo.fetch_rows_for_tab("processed", limit=5000)
    if folder:
        rows = [row for row in rows if in_folder(row.get("path_in_seafile"), folder)]
    total = len(rows)
    rows = rows[offset:offset + limit]
    return jsonify(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [processed_json(row) for row in rows],
        }
    )


@bp.get("/deleted")
@require_auth
def deleted_list():
    """Постраничный список удалённых файлов."""
    limit, offset = _paging()
    rows = repo.fetch_rows_for_tab("deleted", limit=5000)
    total = len(rows)
    rows = rows[offset:offset + limit]
    return jsonify(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [deleted_json(row) for row in rows],
        }
    )


@bp.get("/processed/<int:file_id>")
@require_auth
def processed_detail(file_id: int):
    """Карточка обработанного файла и его исходники."""
    row = repo.get_processed_by_id(file_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    sources = repo.get_sources_for_processed(file_id)
    return jsonify(
        {
            "item": processed_json(row),
            "sources": [
                source_json(source, bool(existing_path(source.get("local_path"))))
                for source in sources
            ],
        }
    )


@bp.get("/processed/<int:file_id>/sources")
@require_auth
def processed_sources(file_id: int):
    """Версии исходников, привязанные к обработанному файлу."""
    if not repo.get_processed_by_id(file_id):
        return jsonify({"error": "not found"}), 404
    return jsonify(
        {
            "items": [
                source_json(source, False)
                for source in repo.get_sources_for_processed(file_id)
            ]
        }
    )


@bp.get("/processed/<int:file_id>/download")
@require_auth
def processed_download(file_id: int):
    """Отдаёт PDF; при отсутствии файла на диске логирует состояние и возвращает понятную ошибку."""
    row = repo.get_processed_by_id(file_id)
    if not row:
        return jsonify({"error": "Запись не найдена"}), 404
    local = existing_path(row.get("local_path"))
    if not local:
        message = missing_file_message(
            "PDF",
            local_path=row.get("local_path"),
            name=row.get("file_name") or row.get("original_name"),
            path_in_seafile=row.get("path_in_seafile"),
            record_id=file_id,
        )
        return jsonify({"error": message}), 404
    return send_file(
        local,
        mimetype="application/pdf",
        download_name=row.get("file_name") or local.name,
        as_attachment=False,
        conditional=True,
    )


@bp.get("/search")
@require_auth
def search():
    """Поиск по processed_files или сгруппированным исходникам."""
    query = (request.args.get("q") or "").strip()
    tab = request.args.get("tab", "processed")
    limit, offset = _paging()
    if not query:
        return jsonify({"total": 0, "limit": limit, "offset": offset, "items": []})

    if tab == "sources":
        total = repo.search_sources_count(query)
        groups = repo.search_source_groups(query, limit, offset)
        items = []
        for versions in groups:
            latest = versions[0]
            pdf = repo.find_processed_pdf(latest.get("path_in_seafile"))
            items.append(
                {
                    "original_name": latest.get("original_name"),
                    "path_in_seafile": latest.get("path_in_seafile"),
                    "versions": [source_json(item, bool(pdf)) for item in versions],
                    "latest": source_json(latest, bool(pdf)),
                }
            )
        return jsonify(
            {"tab": "sources", "total": total, "limit": limit, "offset": offset,
             "items": items}
        )

    total = repo.search_processed_count(query)
    rows = repo.search_processed(query, limit, offset)
    return jsonify(
        {
            "tab": "processed",
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [processed_json(row) for row in rows],
        }
    )
