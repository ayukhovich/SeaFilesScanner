import posixpath
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from database import (
    count_scan_days,
    count_scan_files_for_day,
    count_scan_files_for_run,
    count_source_files,
    find_processed_pdf,
    get_processed_pdfs_for_paths,
    get_scan_day_summary,
    get_scan_days,
    get_scan_file_by_id,
    get_scan_files_for_day,
    get_scan_files_for_run,
    get_scan_run_by_id,
    get_scan_runs_for_day,
    get_source_files_page,
    get_source_versions_for_path,
)
from web_local import check_auth

router = APIRouter(
    prefix="/api",
    tags=["scans"],
    dependencies=[Depends(check_auth)],
)
sources_router = APIRouter(
    prefix="/api",
    tags=["sources"],
    dependencies=[Depends(check_auth)],
)


def _local(value) -> str | None:
    if not value:
        return None
    text = str(value)[:19].replace("T", " ")
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text


def _human_size(size) -> str:
    if not size:
        return "0 B"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _folder_of(path_in_seafile: str | None) -> str:
    if not path_in_seafile:
        return "/"
    folder = posixpath.dirname(str(path_in_seafile).replace("\\", "/"))
    return "/" if folder in (".", "") else folder


class ScanDay(BaseModel):
    day: str
    first_at: str | None = None
    last_at: str | None = None
    runs: int = 0
    total: int = 0
    added: int = 0
    changed: int = 0
    success: int = 0
    copied: int = 0
    skipped: int = 0
    failed: int = 0


class ScanRun(BaseModel):
    id: int
    started_at: str | None = None
    finished_at: str | None = None
    status: str | None = None
    source: str | None = None
    total: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    copied: int = 0
    added: int = 0
    changed: int = 0
    error: str | None = None


class ScanFile(BaseModel):
    id: int
    run_id: int
    original_name: str | None = None
    path_in_seafile: str | None = None
    action: str | None = None
    status: str | None = None
    pdf_name: str | None = None
    has_pdf: bool = False
    error: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    source: str | None = None


class ScanDaysPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ScanDay]


class ScanFilesPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ScanFile]


class ScanFileVersion(BaseModel):
    id: int
    version_num: int | None = None
    created_at: str | None = None
    file_size: int | None = None
    file_size_h: str = "0 B"
    sha256: str | None = None
    has_pdf: bool = False
    pdf_url: str | None = None
    source_url: str


class ScanFileVersions(BaseModel):
    file_id: int
    original_name: str | None = None
    path_in_seafile: str | None = None
    scan_pdf_url: str | None = None
    items: list[ScanFileVersion]


class SourceFileRow(BaseModel):
    id: int
    original_name: str | None = None
    path_in_seafile: str | None = None
    folder: str = "/"
    version_num: int | None = None
    versions: int = 0
    updated_at: str | None = None
    file_size: int | None = None
    file_size_h: str = "0 B"
    sha256: str | None = None
    has_pdf: bool = False
    pdf_url: str | None = None
    source_url: str
    versions_url: str


class SourceFilesPage(BaseModel):
    total: int
    limit: int
    offset: int
    sort: str
    items: list[SourceFileRow]


class ScanDayDetail(BaseModel):
    day: date
    summary: ScanDay | None = None
    runs: list[ScanRun]
    files: ScanFilesPage


class ScanRunDetail(BaseModel):
    run: ScanRun
    files: ScanFilesPage


def _day(row) -> ScanDay:
    data = dict(row)
    data["first_at"] = _local(data.get("first_at"))
    data["last_at"] = _local(data.get("last_at"))
    return ScanDay(**data)


def _run(row) -> ScanRun:
    data = dict(row)
    data["started_at"] = _local(data.get("started_at"))
    data["finished_at"] = _local(data.get("finished_at"))
    return ScanRun(**data)


def _file(row) -> ScanFile:
    data = dict(row)
    data["created_at"] = _local(data.get("created_at"))
    data["started_at"] = _local(data.get("started_at"))
    data["has_pdf"] = bool(data.get("pdf_name"))
    return ScanFile(**data)


@router.get("/scans/days", response_model=ScanDaysPage,
            summary="Дни сканирований")
def scan_days(
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return ScanDaysPage(
        total=count_scan_days(),
        limit=limit,
        offset=offset,
        items=[_day(r) for r in get_scan_days(limit, offset)],
    )


@router.get("/scans/days/{day}", response_model=ScanDayDetail,
            summary="Детали сканирований за день")
def scan_day(
    day: date,
    run_limit: int = Query(50, ge=1, le=100),
    run_offset: int = Query(0, ge=0),
    file_limit: int = Query(50, ge=1, le=200),
    file_offset: int = Query(0, ge=0),
    status: str | None = Query(
        None, pattern="^(added|success|copied|skipped|failed)$"),
):
    day_s = day.isoformat()
    summary_row = get_scan_day_summary(day_s)
    if not summary_row:
        raise HTTPException(404, "За этот день сканирований нет")
    runs = get_scan_runs_for_day(day_s, run_limit, run_offset)
    files = get_scan_files_for_day(
        day_s, file_limit, file_offset, status=status
    )
    return ScanDayDetail(
        day=day,
        summary=_day(summary_row),
        runs=[_run(r) for r in runs],
        files=ScanFilesPage(
            total=count_scan_files_for_day(day_s, status=status),
            limit=file_limit,
            offset=file_offset,
            items=[_file(r) for r in files],
        ),
    )


@router.get("/scans/runs/{run_id}", response_model=ScanRunDetail,
            summary="Детали запуска сканирования")
def scan_run(
    run_id: int,
    file_limit: int = Query(100, ge=1, le=200),
    file_offset: int = Query(0, ge=0),
):
    row = get_scan_run_by_id(run_id)
    if not row:
        raise HTTPException(404, "Сканирование не найдено")
    files = get_scan_files_for_run(run_id, file_limit, file_offset)
    return ScanRunDetail(
        run=_run(row),
        files=ScanFilesPage(
            total=count_scan_files_for_run(run_id),
            limit=file_limit,
            offset=file_offset,
            items=[_file(r) for r in files],
        ),
    )


@router.get("/scans/runs/{run_id}/files", response_model=ScanFilesPage,
            summary="Файлы запуска сканирования")
def scan_run_files(
    run_id: int,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    if not get_scan_run_by_id(run_id):
        raise HTTPException(404, "Сканирование не найдено")
    return ScanFilesPage(
        total=count_scan_files_for_run(run_id),
        limit=limit,
        offset=offset,
        items=[
            _file(r) for r in get_scan_files_for_run(run_id, limit, offset)
        ],
    )


@router.get("/scans/files/{file_id}/open",
            summary="Открыть файл сканирования")
def scan_file_open(file_id: int):
    row = get_scan_file_by_id(file_id)
    if not row:
        raise HTTPException(404, "Файл сканирования не найден")

    pdf = find_processed_pdf(
        row["path_in_seafile"], file_name=row["pdf_name"]
    ) or find_processed_pdf(row["path_in_seafile"])
    if pdf:
        return RedirectResponse(
            f"/web/download/pdf-by-id/{pdf['id']}", status_code=307
        )

    versions = get_source_versions_for_path(row["path_in_seafile"])
    if versions:
        return RedirectResponse(
            f"/web/download/source/{versions[0]['id']}", status_code=307
        )
    raise HTTPException(404, "Файл не найден на диске")


@router.get("/scans/files/{file_id}/versions",
            response_model=ScanFileVersions,
            summary="Версии файла сканирования")
def scan_file_versions(file_id: int):
    row = get_scan_file_by_id(file_id)
    if not row:
        raise HTTPException(404, "Файл сканирования не найден")

    pdf = find_processed_pdf(
        row["path_in_seafile"], file_name=row["pdf_name"]
    ) or find_processed_pdf(row["path_in_seafile"])
    items = []
    for v in get_source_versions_for_path(row["path_in_seafile"]):
        version_pdf = (
            find_processed_pdf(row["path_in_seafile"], sha256=v["sha256"])
            if v["sha256"] else None
        )
        items.append(ScanFileVersion(
            id=v["id"],
            version_num=v["version_num"],
            created_at=_local(v["created_at"]),
            file_size=v["file_size"],
            file_size_h=_human_size(v["file_size"]),
            sha256=(v["sha256"] or "")[:16] or None,
            has_pdf=version_pdf is not None,
            pdf_url=(
                f"/web/download/pdf-by-id/{version_pdf['id']}"
                if version_pdf else None
            ),
            source_url=f"/web/download/source/{v['id']}",
        ))

    return ScanFileVersions(
        file_id=file_id,
        original_name=row["original_name"],
        path_in_seafile=row["path_in_seafile"],
        scan_pdf_url=(
            f"/web/download/pdf-by-id/{pdf['id']}" if pdf else None
        ),
        items=items,
    )


@sources_router.get("/sources", response_model=SourceFilesPage,
                    summary="Исходные файлы")
def sources_list(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: str = Query("updated_desc",
                      pattern="^(updated_desc|updated_asc)$"),
):
    rows = get_source_files_page(limit, offset, sort)
    pdf_rows = get_processed_pdfs_for_paths(
        [r["path_in_seafile"] for r in rows]
    )
    pdf_by_path: dict[str, object] = {}
    pdf_by_sha: dict[tuple[str, str], object] = {}
    for p in pdf_rows:
        path = p["path_in_seafile"]
        if not path:
            continue
        pdf_by_path.setdefault(path, p)
        if p["sha256"]:
            pdf_by_sha.setdefault((path, p["sha256"]), p)

    items = []
    for r in rows:
        path = r["path_in_seafile"]
        pdf = (
            pdf_by_sha.get((path, r["sha256"]))
            if path and r["sha256"] else None
        ) or pdf_by_path.get(path)
        items.append(SourceFileRow(
            id=r["id"],
            original_name=r["original_name"],
            path_in_seafile=path,
            folder=_folder_of(path),
            version_num=r["version_num"],
            versions=r["version_count"],
            updated_at=_local(r["created_at"]),
            file_size=r["file_size"],
            file_size_h=_human_size(r["file_size"]),
            sha256=(r["sha256"] or "")[:16] or None,
            has_pdf=pdf is not None,
            pdf_url=(
                f"/web/download/pdf-by-id/{pdf['id']}" if pdf else None
            ),
            source_url=f"/web/download/source/{r['id']}",
            versions_url=f"/web/source/{r['id']}/versions",
        ))

    return SourceFilesPage(
        total=count_source_files(),
        limit=limit,
        offset=offset,
        sort=sort,
        items=items,
    )
