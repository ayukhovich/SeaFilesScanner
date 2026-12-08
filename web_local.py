"""
Web UI БЕЗ Seafile.
- Читает только SQLite (processed_files, deleted_files, source_files).
- Группирует данные по папкам.
- Отдаёт файлы с диска.
- Отправляет версии (исходник + PDF) и записи processed_files (PDF + исходник) на email.
- Не обращается к Seafile API.
"""
import logging
import posixpath
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from settings import settings, resolve_local_path
from database import get_db, get_source_by_id
from email_sender import send_source_version, send_processed_file

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/web", tags=["web-local"])
templates = Jinja2Templates(directory="templates")
security = HTTPBasic()


# ============================================================
# Авторизация
# ============================================================
def check_auth(creds: HTTPBasicCredentials = Depends(security)):
    ok_user = secrets.compare_digest(creds.username, settings.web_ui_user)
    ok_pass = secrets.compare_digest(creds.password, settings.web_ui_password)
    if not (ok_user and ok_pass):
        raise HTTPException(
            401, "Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )


# ============================================================
# Утилиты
# ============================================================
def _human_size(size) -> str:
    if not size:
        return "0 B"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _ctx(request: Request, **kwargs) -> dict:
    return {
        "request": request,
        "title": settings.web_ui_title,
        "seafile_enabled": False,
        **kwargs,
    }


def _folder_of(path_in_seafile: str | None) -> str:
    """Родительская папка из path_in_seafile (POSIX-разделители)."""
    if not path_in_seafile:
        return "/"
    folder = posixpath.dirname(path_in_seafile)
    return "/" if folder in (".", "") else folder


def _to_local_datetime(value) -> str:
    """SQLite CURRENT_TIMESTAMP (UTC) → локальное 'YYYY-MM-DD HH:MM:SS'."""
    if not value:
        return ""
    text = str(value)[:19].replace("T", " ")
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text


def _processed_row_to_dict(r) -> dict:
    d = dict(r)
    d["added_at"] = _to_local_datetime(d.get("created_at"))
    return d


def _find_pdf_for_source(source_row) -> Path | None:
    with get_db() as conn:
        row = conn.execute("""
            SELECT local_path FROM processed_files
            WHERE path_in_seafile = ?
            ORDER BY id DESC LIMIT 1
        """, (source_row["path_in_seafile"],)).fetchone()
        local = resolve_local_path(row["local_path"]) if row else None
        if not local or not local.exists():
            row = conn.execute("""
                SELECT local_path FROM processed_files
                WHERE original_name = ?
                ORDER BY id DESC LIMIT 1
            """, (source_row["original_name"],)).fetchone()
    local = resolve_local_path(row["local_path"]) if row else None
    if local and local.exists():
        return local
    return None


def _pdf_index(conn) -> tuple[dict[str, Path], dict[str, Path]]:
    by_path: dict[str, Path] = {}
    by_name: dict[str, Path] = {}
    rows = conn.execute("""
        SELECT path_in_seafile, original_name, local_path
        FROM processed_files
        ORDER BY id DESC
    """).fetchall()
    for row in rows:
        path = resolve_local_path(row["local_path"])
        if not path or not path.exists():
            continue
        if row["path_in_seafile"]:
            by_path.setdefault(row["path_in_seafile"], path)
        if row["original_name"]:
            by_name.setdefault(row["original_name"], path)
    return by_path, by_name


def _source_row_to_dict(r) -> dict:
    pdf = _find_pdf_for_source(r)
    return {
        "id": r["id"],
        "version_num": r["version_num"],
        "created_at": _to_local_datetime(r["created_at"]),
        "file_created_at": (str(r["file_created_at"])[:19].replace("T", " ")
                            if r["file_created_at"]
                            else _to_local_datetime(r["created_at"])),
        "file_size_h": _human_size(r["file_size"]),
        "sha256": (r["sha256"] or "-")[:16],
        "crc32": r["crc32"] or "-",
        "original_name": r["original_name"],
        "path_in_seafile": r["path_in_seafile"],
        "has_pdf": pdf is not None,
    }


def _group_by_folder(rows) -> list[dict]:
    by_folder: dict[str, list] = {}
    for r in rows:
        d = _processed_row_to_dict(r)
        by_folder.setdefault(_folder_of(d.get("path_in_seafile")), []).append(d)
    return [
        {"folder": folder, "items": items}
        for folder, items in sorted(by_folder.items())
    ]


def _finalize_tree(node) -> dict:
    children = [
        _finalize_tree(child)
        for child in sorted(node["children"].values(),
                            key=lambda c: c["name"].lower())
    ]
    total = len(node["direct"]) + sum(child["total"] for child in children)
    return {
        "name": node["name"],
        "path": node["path"],
        "direct": node["direct"],
        "children": children,
        "total": total,
    }


def _build_folder_tree(grouped) -> list[dict]:
    root = {"name": "/", "path": "/", "children": {}, "direct": []}
    for group in grouped:
        folder = group["folder"]
        node = root
        if folder and folder not in (".", "/"):
            acc = ""
            for part in (p for p in folder.split("/") if p):
                acc = f"{acc}/{part}"
                node = node["children"].setdefault(
                    part,
                    {"name": part, "path": acc, "children": {}, "direct": []},
                )
        node["direct"] = group["items"]
    return _finalize_tree(root)["children"]


def _items_for_folder(grouped, folder: str | None) -> list:
    if not folder:
        return []
    prefix = folder.rstrip("/") + "/"
    items = []
    for group in grouped:
        group_folder = group["folder"]
        if group_folder == folder or group_folder.startswith(prefix):
            items.extend(group["items"])
    items.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return items


def _filter_groups(grouped, folder: str | None) -> list[dict]:
    if not folder:
        return grouped
    prefix = folder.rstrip("/") + "/"
    return [
        group for group in grouped
        if group["folder"] == folder or group["folder"].startswith(prefix)
    ]


# ============================================================
# Главная = статистика
# ============================================================
@router.get("/", response_class=HTMLResponse, dependencies=[Depends(check_auth)])
async def web_home(request: Request):
    return await _render_stats(request)


@router.get("/stats", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_stats(request: Request):
    return await _render_stats(request)


@router.get("/scans", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_scans(request: Request):
    return templates.TemplateResponse("scans.html", _ctx(request))


async def _render_stats(request: Request):
    notice = request.query_params.get("notice")
    notice_class = request.query_params.get("cls", "success")

    active_tab = request.query_params.get("tab", "processed")
    if active_tab not in ("processed", "recent", "deleted", "sources"):
        active_tab = "processed"
    selected_folder = request.query_params.get("folder") or None

    with get_db() as conn:
        processed = conn.execute("""
            SELECT p.*, (
                SELECT id FROM source_files s
                WHERE s.repo_id = p.repo_id
                  AND s.path_in_seafile = p.path_in_seafile
                ORDER BY s.version_num DESC LIMIT 1
            ) AS source_id
            FROM processed_files p
            ORDER BY p.created_at DESC LIMIT 500
        """).fetchall()

        recent = conn.execute("""
            SELECT p.*, (
                SELECT id FROM source_files s
                WHERE s.repo_id = p.repo_id
                  AND s.path_in_seafile = p.path_in_seafile
                ORDER BY s.version_num DESC LIMIT 1
            ) AS source_id
            FROM processed_files p
            WHERE p.created_at >= datetime('now', '-1 day')
            ORDER BY p.created_at DESC
        """).fetchall()

        deleted = conn.execute(
            "SELECT * FROM deleted_files ORDER BY deleted_at DESC LIMIT 500"
        ).fetchall()

        sources = conn.execute("""
            SELECT * FROM source_files
            ORDER BY path_in_seafile, version_num DESC
            LIMIT 1000
        """).fetchall()

        pdf_by_path, pdf_by_name = _pdf_index(conn)

    # ---- группировка по папкам ----
    processed_grouped = _group_by_folder(processed)
    recent_grouped = _group_by_folder(recent)

    deleted_by_folder: dict[str, list] = {}
    for r in deleted:
        d = dict(r)
        deleted_by_folder.setdefault(_folder_of(d.get("path_in_seafile")), []).append(d)

    sources_by_folder: dict[str, dict[str, dict]] = {}
    sources_tree_by_folder: dict[str, list] = {}
    for r in sources:
        d = dict(r)
        d["created_at"] = _to_local_datetime(d.get("created_at"))
        d["file_created_at"] = (str(d["file_created_at"])[:19].replace("T", " ")
                                if d.get("file_created_at")
                                else d["created_at"])
        folder = _folder_of(d.get("path_in_seafile"))
        path_key = d.get("path_in_seafile") or d.get("original_name")
        sources_tree_by_folder.setdefault(folder, []).append(d)
        bucket = sources_by_folder.setdefault(folder, {})
        if path_key not in bucket:
            has_pdf = bool(
                (d.get("path_in_seafile")
                 and pdf_by_path.get(d["path_in_seafile"]))
                or pdf_by_name.get(d["original_name"])
            )
            bucket[path_key] = {
                "original_name": d["original_name"],
                "path_in_seafile": d["path_in_seafile"],
                "first_id": d["id"],
                "versions": [],
                "has_pdf": has_pdf,
            }
        d["size_human"] = _human_size(d.get("file_size"))
        bucket[path_key]["versions"].append(d)

    deleted_grouped = [
        {"folder": folder, "items": items}
        for folder, items in sorted(deleted_by_folder.items())
    ]
    sources_grouped = [
        {
            "folder": folder,
            "files": sorted(bucket.values(), key=lambda x: x["original_name"]),
        }
        for folder, bucket in sorted(sources_by_folder.items())
    ]

    deleted_tree = _build_folder_tree(deleted_grouped)
    sources_tree = _build_folder_tree([
        {"folder": folder, "items": items}
        for folder, items in sorted(sources_tree_by_folder.items())
    ])
    deleted_visible = _filter_groups(deleted_grouped, selected_folder)
    sources_visible = _filter_groups(sources_grouped, selected_folder)
    deleted_visible_count = sum(len(g["items"]) for g in deleted_visible)
    sources_visible_count = sum(
        len(f["versions"]) for g in sources_visible for f in g["files"]
    )

    all_folders = (set(deleted_by_folder) |
                   set(sources_by_folder) |
                   {g["folder"] for g in processed_grouped})

    # ---- выбранная вкладка и папка ----
    if active_tab == "recent":
        current_grouped = recent_grouped
        current_rows = recent
        default_label = "Все изменённые за последний день"
    elif active_tab == "processed":
        current_grouped = processed_grouped
        current_rows = processed
        default_label = "Все изменённые файлы"
    else:
        current_grouped = []
        current_rows = []
        default_label = ""

    if selected_folder:
        selected_items = _items_for_folder(current_grouped, selected_folder)
        selected_label = f"📁 {selected_folder}"
        if any(_folder_of(r.get("path_in_seafile")) != selected_folder
               for r in selected_items):
            selected_label += " (включая подпапки)"
    else:
        selected_items = [_processed_row_to_dict(r) for r in current_rows]
        selected_label = default_label

    return templates.TemplateResponse(
        "stats_local.html",
        _ctx(
            request,
            active_tab=active_tab,
            processed_grouped=processed_grouped,
            processed_tree=_build_folder_tree(processed_grouped),
            processed_count=len(processed),
            recent_grouped=recent_grouped,
            recent_tree=_build_folder_tree(recent_grouped),
            recent_count=len(recent),
            deleted_grouped=deleted_grouped,
            deleted_tree=deleted_tree,
            deleted_visible=deleted_visible,
            deleted_visible_count=deleted_visible_count,
            deleted_count=len(deleted),
            sources_grouped=sources_grouped,
            sources_tree=sources_tree,
            sources_visible=sources_visible,
            sources_visible_count=sources_visible_count,
            sources_count=len(sources),
            folders_count=len(all_folders),
            selected_folder=selected_folder,
            selected_items=selected_items,
            selected_label=selected_label,
            notice=notice,
            notice_class=notice_class,
        ),
    )


# ============================================================
# Скачивание PDF по ID
# ============================================================
@router.get("/download/pdf-by-id/{file_id}",
            dependencies=[Depends(check_auth)])
async def web_download_pdf_by_id(file_id: int):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM processed_files WHERE id = ?", (file_id,)
        ).fetchone()
    local = resolve_local_path(row["local_path"]) if row else None
    if not local or not local.exists():
        raise HTTPException(404, "PDF не найден на диске")
    return FileResponse(
        local,
        filename=row["file_name"],
        media_type="application/pdf",
        content_disposition_type="inline",
    )


@router.get("/download/pdf-by-source/{source_id}",
            dependencies=[Depends(check_auth)])
async def web_download_pdf_by_source(source_id: int):
    row = get_source_by_id(source_id)
    if not row:
        raise HTTPException(404, "Исходник не найден")
    pdf = _find_pdf_for_source(row)
    if not pdf:
        raise HTTPException(404, "PDF не найден на диске")
    return FileResponse(
        pdf,
        filename=f"{Path(row['original_name']).stem}.pdf",
        media_type="application/pdf",
        content_disposition_type="inline",
    )


# ============================================================
# Скачивание исходника
# ============================================================
@router.get("/download/source/{source_id}",
            dependencies=[Depends(check_auth)])
async def web_download_source(source_id: int):
    row = get_source_by_id(source_id)
    local = resolve_local_path(row["local_path"]) if row else None
    if not local or not local.exists():
        raise HTTPException(404, "Исходный файл не найден")
    return FileResponse(local, filename=row["original_name"])


# ============================================================
# Список всех исходников (группировка по папкам)
# ============================================================
@router.get("/sources", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_sources(request: Request):
    return templates.TemplateResponse("sources.html", _ctx(request))


# ============================================================
# Страница версий файла
# ============================================================
@router.get("/source/{source_id}/versions", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_source_versions(request: Request, source_id: int):
    row = get_source_by_id(source_id)
    if not row:
        raise HTTPException(404, "Файл не найден")

    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num DESC
        """, (row["path_in_seafile"],)).fetchall()

    versions = [_source_row_to_dict(r) for r in rows]
    notice = request.query_params.get("notice")
    notice_class = request.query_params.get("cls", "success")

    return templates.TemplateResponse(
        "source_versions.html",
        _ctx(
            request,
            source_id=source_id,
            original_name=row["original_name"],
            path_in_seafile=row["path_in_seafile"],
            versions=versions,
            notice=notice,
            notice_class=notice_class,
        ),
    )


# ============================================================
# Отправка ОДНОЙ версии (исходник + PDF)
# ============================================================
@router.post("/source/{source_id}/send-email", response_class=HTMLResponse,
             dependencies=[Depends(check_auth)])
async def web_send_version_email(request: Request, source_id: int):
    row = get_source_by_id(source_id)
    if not row:
        raise HTTPException(404, "Версия не найдена")

    ok = send_source_version(row)
    msg = "✅ Письмо отправлено (исходник + PDF)" if ok else "❌ Ошибка отправки (см. лог)"
    cls = "success" if ok else "error"

    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num DESC
        """, (row["path_in_seafile"],)).fetchall()
    versions = [_source_row_to_dict(r) for r in rows]

    return templates.TemplateResponse(
        "source_versions.html",
        _ctx(
            request,
            source_id=source_id,
            original_name=row["original_name"],
            path_in_seafile=row["path_in_seafile"],
            versions=versions,
            notice=msg,
            notice_class=cls,
        ),
    )


# ============================================================
# Отправка ВСЕХ версий файла
# ============================================================
@router.post("/source/{source_id}/send-all", response_class=HTMLResponse,
             dependencies=[Depends(check_auth)])
async def web_send_all_versions(request: Request, source_id: int):
    row = get_source_by_id(source_id)
    if not row:
        raise HTTPException(404, "Файл не найден")

    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num ASC
        """, (row["path_in_seafile"],)).fetchall()

    sent = 0
    for r in rows:
        if send_source_version(r):
            sent += 1

    if sent == len(rows):
        msg = f"✅ Отправлено {sent}/{len(rows)} версий (исходник + PDF)"
        cls = "success"
    else:
        msg = f"⚠️ Отправлено {sent}/{len(rows)} (см. лог)"
        cls = "error"

    return RedirectResponse(
        url=f"/web/source/{source_id}/versions?notice={quote(msg)}&cls={cls}",
        status_code=303,
    )


# ============================================================
# Отправка записи из processed_files (PDF + исходник)
# ============================================================
@router.post("/processed/{file_id}/send-email", response_class=HTMLResponse,
             dependencies=[Depends(check_auth)])
async def web_send_processed_email(request: Request, file_id: int):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM processed_files WHERE id = ?", (file_id,)
        ).fetchone()
    if not row:
        raise HTTPException(404, "Запись не найдена")

    ok = send_processed_file(row)
    msg = "✅ Письмо отправлено (PDF + исходник)" if ok else "❌ Ошибка отправки (см. лог)"
    cls = "success" if ok else "error"

    return RedirectResponse(
        url=f"/web/stats?notice={quote(msg)}&cls={cls}",
        status_code=303,
    )


# ============================================================
# Отчёты
# ============================================================
@router.get("/reports", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_reports(request: Request):
    return templates.TemplateResponse(
        "reports.html",
        _ctx(request, report_html=None),
    )


@router.get("/reports/periodic", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_periodic(request: Request):
    from reports import build_periodic_report_html
    html = build_periodic_report_html()
    return templates.TemplateResponse(
        "reports.html",
        _ctx(request, report_html=html),
    )


@router.get("/reports/morning", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_morning(request: Request):
    from reports import build_daily_report_html
    html = build_daily_report_html(is_morning=True)
    return templates.TemplateResponse(
        "reports.html",
        _ctx(request, report_html=html),
    )


@router.get("/reports/evening", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_evening(request: Request):
    from reports import build_daily_report_html
    html = build_daily_report_html(is_morning=False)
    return templates.TemplateResponse(
        "reports.html",
        _ctx(request, report_html=html),
    )