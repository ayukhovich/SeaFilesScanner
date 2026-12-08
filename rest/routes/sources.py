"""Endpoints for versioned source files."""

from flask import Blueprint, jsonify, request, send_file

from core import repo
from core.services.storage import existing_path, missing_file_message
from rest.auth import require_auth
from rest.serialize import source_json
from settings import settings

bp = Blueprint("sources", __name__, url_prefix="/api/sources")


def _paging() -> tuple[int, int]:
    try:
        limit = max(1, min(int(request.args.get("limit", 100)), 100))
    except ValueError:
        limit = 100
    try:
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        offset = 0
    return limit, offset


def _pdf_row(source_row: dict):
    return repo.get_processed_pdf_for_source(source_row)


@bp.get("")
@require_auth
def sources_list():
    limit, offset = _paging()
    sort = request.args.get("sort", "name")
    folder = request.args.get("folder") or None
    total, groups = repo.list_source_groups(limit, offset, sort, folder)

    items = []
    for versions in groups:
        latest = versions[0]
        latest_pdf = _pdf_row(latest)
        items.append(
            {
                "original_name": latest.get("original_name"),
                "path_in_seafile": latest.get("path_in_seafile"),
                "versions_count": len(versions),
                "latest": source_json(latest, latest_pdf is not None),
                "versions": [
                    source_json(version, _pdf_row(version) is not None)
                    for version in versions
                ],
            }
        )

    return jsonify(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "sort": sort,
            "folder": folder,
            "items": items,
        }
    )


@bp.get("/<int:source_id>")
@require_auth
def source_detail(source_id: int):
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    versions = repo.get_source_versions_for_path(row.get("path_in_seafile"))
    return jsonify(
        {
            "item": source_json(row, _pdf_row(row) is not None),
            "versions": [
                source_json(version, _pdf_row(version) is not None)
                for version in versions
            ],
        }
    )


@bp.get("/<int:source_id>/versions")
@require_auth
def source_versions(source_id: int):
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    versions = repo.get_source_versions_for_path(row.get("path_in_seafile"))
    return jsonify(
        {
            "source_id": source_id,
            "original_name": row.get("original_name"),
            "path_in_seafile": row.get("path_in_seafile"),
            "items": [
                source_json(version, _pdf_row(version) is not None)
                for version in versions
            ],
        }
    )


@bp.get("/<int:source_id>/pdf-exists")
@require_auth
def source_pdf_exists(source_id: int):
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify({"exists": _pdf_row(row) is not None})


@bp.get("/<int:source_id>/download")
@require_auth
def source_download(source_id: int):
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "Source file not found"}), 404
    local = existing_path(row.get("local_path"))
    if not local:
        message = missing_file_message(
            "Source file",
            local_path=row.get("local_path"),
            name=row.get("original_name"),
            path_in_seafile=row.get("path_in_seafile"),
            record_id=source_id,
        )
        return jsonify({"error": message}), 404
    return send_file(
        local,
        download_name=row.get("original_name") or local.name,
        as_attachment=True,
        conditional=True,
    )


@bp.get("/<int:source_id>/pdf")
@require_auth
def source_pdf(source_id: int):
    row = repo.get_source_by_id(source_id)
    if not row:
        return jsonify({"error": "Source file not found"}), 404
    pdf_row = _pdf_row(row)
    local = existing_path(pdf_row.get("local_path")) if pdf_row else None
    if not local:
        message = missing_file_message(
            "PDF",
            local_path=(pdf_row or {}).get("local_path"),
            name=(pdf_row or {}).get("file_name") or row.get("original_name"),
            path_in_seafile=row.get("path_in_seafile"),
            record_id=source_id,
        )
        return jsonify({"error": message}), 404
    name = f"{settings.download_dir.name}/{local.name}"
    return send_file(
        local,
        mimetype="application/pdf",
        download_name=name,
        as_attachment=False,
        conditional=True,
    )


@bp.get("/diff/pdf")
@require_auth
def source_pdf_diff():
    """Generate (if needed) and return cached visual PDF diff for two source versions."""
    try:
        left_id = int(request.args.get("left", ""))
        right_id = int(request.args.get("right", ""))
    except (TypeError, ValueError):
        return jsonify({"error": "left and right source ids are required"}), 400
    try:
        from core.services.pdf_diff import PdfDiffError, get_or_create_diff
    except Exception as exc:
        return jsonify({"error": f"visual diff is unavailable: {exc}"}), 503
    try:
        diff = get_or_create_diff(left_id, right_id)
    except PdfDiffError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"failed to generate diff: {exc}"}), 500

    local = existing_path(diff.get("local_path"))
    if not local:
        return jsonify({"error": "diff file not found"}), 404
    return send_file(
        local,
        mimetype="application/pdf",
        download_name=f"diff_{left_id}_{right_id}.pdf",
        as_attachment=False,
        conditional=True,
    )
