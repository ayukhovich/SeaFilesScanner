import logging
import os
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request, HTTPException, Query, Depends
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from settings import settings
from seafile_client import get_libraries, list_dir, get_file_history, download_file
from converter import convert_to_pdf
from database import get_db, get_source_by_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/web", tags=["web"])
templates = Jinja2Templates(directory="templates")

security = HTTPBasic()


def check_auth(creds: HTTPBasicCredentials = Depends(security)):
    ok_user = secrets.compare_digest(creds.username, settings.web_ui_user)
    ok_pass = secrets.compare_digest(creds.password, settings.web_ui_password)
    if not (ok_user and ok_pass):
        raise HTTPException(401, "Unauthorized",
                            headers={"WWW-Authenticate": "Basic"})


def _human_size(size):
    if not size:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _human_time(ts):
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "-"


def _ctx(request: Request, **kwargs) -> dict:
    return {"request": request, "title": settings.web_ui_title, **kwargs}


# ---------- Библиотеки ----------
@router.get("/", response_class=HTMLResponse, dependencies=[Depends(check_auth)])
async def web_libraries(request: Request):
    libs = get_libraries()
    error = None if libs else "Не удалось получить библиотеки Seafile"
    return templates.TemplateResponse(
        "libraries.html", _ctx(request, libraries=libs or [], error=error)
    )


# ---------- Навигация ----------
@router.get("/dir/{repo_id:path}", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_dir(request: Request, repo_id: str):
    if "/" in repo_id:
        repo, _, sub = repo_id.partition("/")
        path = "/" + sub.rstrip("/")
    else:
        repo = repo_id
        path = "/"

    items_raw = list_dir(repo, path)
    if items_raw is None:
        return templates.TemplateResponse(
            "dir.html", _ctx(request, repo_id=repo, path=path, items=[],
                             parent_path="/", error="Не удалось прочитать папку")
        )

    items = [{
        "type": it.get("type"),
        "name": it.get("name"),
        "path": it.get("path"),
        "size_human": _human_size(it.get("size")),
        "mtime_human": _human_time(it.get("mtime")),
    } for it in items_raw]

    parent = os.path.dirname(path.rstrip("/")) or "/"
    return templates.TemplateResponse(
        "dir.html", _ctx(request, repo_id=repo, path=path, items=items, parent_path=parent)
    )


# ---------- Файл: версии ----------
@router.get("/file/{repo_id:path}", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_file(request: Request, repo_id: str):
    repo, _, sub = repo_id.partition("/")
    path = "/" + sub
    file_name = os.path.basename(path)

    versions_raw = get_file_history(repo, path) or []
    recent = versions_raw[: settings.file_versions_limit]

    versions = []
    with get_db() as conn:
        for v in recent:
            row = conn.execute("""
                SELECT id FROM source_files
                WHERE repo_id = ? AND path_in_seafile = ? AND commit_id = ?
            """, (repo, path, v["commit_id"])).fetchone()
            versions.append({
                "commit_id": v["commit_id"],
                "date": _human_time(v["mtime"]),
                "author": v.get("creator_name", "N/A"),
                "size_human": _human_size(v.get("size")),
                "source_id": row["id"] if row else None,
            })

    parent = os.path.dirname(path) or "/"
    return templates.TemplateResponse(
        "file.html",
        _ctx(request, repo_id=repo, path=path, file_name=file_name,
             versions=versions, parent_path=parent),
    )


# ---------- Скачивание ----------
@router.get("/download/pdf/{repo_id:path}", dependencies=[Depends(check_auth)])
async def web_download_pdf(repo_id: str, commit_id: str = Query(...)):
    repo, _, sub = repo_id.partition("/")
    path = "/" + sub
    ext = os.path.splitext(path)[1].lower()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = os.path.basename(path)
    raw = settings.download_dir / f"{ts}_{base}"
    pdf = settings.download_dir / f"{ts}_{os.path.splitext(base)[0]}.pdf"

    if not download_file(repo, path, raw, commit_id):
        raise HTTPException(500, "Не удалось скачать файл из Seafile")

    if ext in settings.convert_extensions:
        if not convert_to_pdf(raw, pdf):
            raise HTTPException(500, "Не удалось конвертировать в PDF")
        return FileResponse(pdf, filename=pdf.name, media_type="application/pdf")
    return FileResponse(raw, filename=raw.name)


@router.get("/download/pdf-by-id/{file_id}", dependencies=[Depends(check_auth)])
async def web_download_pdf_by_id(file_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM processed_files WHERE id = ?", (file_id,)).fetchone()
    if not row or not row["local_path"] or not Path(row["local_path"]).exists():
        raise HTTPException(404, "PDF не найден")
    return FileResponse(row["local_path"], filename=row["file_name"],
                        media_type="application/pdf")


@router.get("/download/source/{source_id}", dependencies=[Depends(check_auth)])
async def web_download_source(source_id: int):
    row = get_source_by_id(source_id)
    if not row or not Path(row["local_path"]).exists():
        raise HTTPException(404, "Исходный файл не найден")
    return FileResponse(row["local_path"], filename=row["original_name"])


# ---------- Статистика ----------
@router.get("/stats", response_class=HTMLResponse, dependencies=[Depends(check_auth)])
async def web_stats(request: Request):
    with get_db() as conn:
        processed = conn.execute("""
            SELECT p.*, (
                SELECT id FROM source_files s
                WHERE s.repo_id = p.repo_id AND s.path_in_seafile = p.path_in_seafile
                ORDER BY s.version_num DESC LIMIT 1
            ) AS source_id
            FROM processed_files p
            ORDER BY p.created_at DESC LIMIT 100
        """).fetchall()
        deleted = conn.execute(
            "SELECT * FROM deleted_files ORDER BY deleted_at DESC LIMIT 100"
        ).fetchall()
        sources = conn.execute(
            "SELECT * FROM source_files ORDER BY created_at DESC LIMIT 100"
        ).fetchall()

    sources_prep = []
    for r in sources:
        d = dict(r)
        d["size_human"] = _human_size(d.get("file_size"))
        sources_prep.append(d)

    return templates.TemplateResponse(
        "stats.html",
        _ctx(
            request,
            processed=[dict(r) for r in processed],
            deleted=[dict(r) for r in deleted],
            sources=sources_prep,
            processed_count=len(processed),
            deleted_count=len(deleted),
            sources_count=len(sources),
        ),
    )


# ---------- Отчёты ----------
@router.get("/reports", response_class=HTMLResponse, dependencies=[Depends(check_auth)])
async def web_reports(request: Request):
    return templates.TemplateResponse("reports.html", _ctx(request, report_html=None))


@router.get("/reports/periodic", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_periodic(request: Request):
    from reports import build_periodic_report_html
    html = build_periodic_report_html()
    return templates.TemplateResponse("reports.html", _ctx(request, report_html=html))


@router.get("/reports/morning", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_morning(request: Request):
    from reports import build_daily_report_html
    html = build_daily_report_html(is_morning=True)
    return templates.TemplateResponse("reports.html", _ctx(request, report_html=html))


@router.get("/reports/evening", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_evening(request: Request):
    from reports import build_daily_report_html
    html = build_daily_report_html(is_morning=False)
    return templates.TemplateResponse("reports.html", _ctx(request, report_html=html))


@router.get("/reports/email-test", response_class=HTMLResponse,
            dependencies=[Depends(check_auth)])
async def web_report_email_test(request: Request):
    from reports import send_daily_email_report
    await send_daily_email_report()
    return templates.TemplateResponse(
        "reports.html",
        _ctx(request, report_html="<p>✅ Письмо отправлено (проверьте лог).</p>"),
    )