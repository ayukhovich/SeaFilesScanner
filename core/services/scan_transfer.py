"""Серверная обработка результатов, загруженных удалёнными scan worker-ами."""
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from werkzeug.datastructures import FileStorage

from core import repo
from core.services.storage import existing_path
from settings import settings

# Worker не знает реальный Seafile repo_id, поэтому scan-файлы пишутся в
# виртуальный репозиторий с предсказуемым путём /test/<relative_path>.
TEST_REPO_ID = "test-repo"
VALID_STATUSES = {"success", "copied", "skipped", "failed"}


def _safe_relative(value: str) -> str:
    """Проверяет, что путь относительный и не выходит за пределы DOWNLOAD_DIR."""
    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        raise ValueError("relative_path is required")
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("relative_path must stay inside INPUT_FOLDER")
    if ":" in path.parts[0]:
        raise ValueError("relative_path must be relative")
    return path.as_posix()


def _safe_name(value: str, relative_path: str) -> str:
    """Оставляет только имя файла, отбрасывая присланные worker-ом каталоги."""
    name = PurePosixPath(str(value or "").replace("\\", "/")).name
    if not name:
        name = PurePosixPath(relative_path).name
    if name in {".", ".."}:
        raise ValueError("invalid original_name")
    return name


def _path_in_seafile(relative_path: str) -> str:
    """Формирует стабильный ключ scan-файла в таблицах processed/source."""
    return f"/test/{relative_path}"


def _target_dir(relative_path: str) -> Path:
    """Создаёт подкаталог DOWNLOAD_DIR, повторяющий структуру INPUT_FOLDER."""
    parts = PurePosixPath(relative_path).parts
    target = settings.download_dir.joinpath(*parts[:-1])
    target.mkdir(parents=True, exist_ok=True)
    return target


def _target_pdf_name(original_name: str, ts: str) -> str:
    """Имя PDF с timestamp: одна версия не перезаписывает предыдущую."""
    ext = PurePosixPath(original_name).suffix.lower()
    if ext == ".pdf":
        return f"{ts}_{original_name}"
    stem = PurePosixPath(original_name).stem
    return f"{ts}_{stem}_{ext.lstrip('.')}.pdf"


def _target_source_name(original_name: str, version_num: int) -> str:
    """Имя версии исходника в формате stem_vN.ext."""
    path = PurePosixPath(original_name)
    return f"{path.stem}_v{version_num}{path.suffix}"


def _save_upload(upload: FileStorage, target: Path) -> None:
    """Атомарно сохраняет upload: сначала во временный файл, затем в target."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
    os.close(handle)
    temp_path = Path(temp_name)
    try:
        upload.save(temp_path)
        if not temp_path.exists() or temp_path.stat().st_size == 0:
            raise ValueError(f"empty upload: {upload.filename or target.name}")
        temp_path.replace(target)
    finally:
        temp_path.unlink(missing_ok=True)


def _find_existing(path_in_seafile: str, sha256: str) -> tuple[dict | None, Path | None]:
    """Ищет запись по хэшу, затем последнюю запись по пути; проверяет файл."""
    row = repo.find_processed_pdf(path_in_seafile, sha256=sha256)
    if not row:
        row = repo.find_processed_pdf(path_in_seafile)
    local = existing_path(row.get("local_path")) if row else None
    return row, local


def _clean_created_at(value: str | None) -> str | None:
    """Нормализует дату файла до SQLite-совместимых 19 символов."""
    text = str(value or "").strip()
    return text[:19] if text else None


def _record_conversion(
    *,
    source_path: str,
    original_name: str,
    source_ext: str,
    source_size: int,
    pdf_path: Path | None,
    status: str,
    error: str | None,
    duration_ms: int,
    sha256: str,
    crc32: str,
) -> None:
    """Пишет журнал конвертации scan worker-а в test_conversions."""
    repo.add_test_conversion(
        source_path=source_path,
        source_name=original_name,
        source_ext=source_ext,
        source_size=max(0, source_size),
        pdf_path=str(pdf_path) if pdf_path else None,
        pdf_size=pdf_path.stat().st_size if pdf_path and pdf_path.exists() else 0,
        status=status,
        error=error,
        duration_ms=max(0, duration_ms),
        sha256=sha256,
        crc32=crc32,
    )


def start_scan(source: str = "remote", total: int = 0) -> int:
    """Создаёт запись о запуске scan и возвращает её id."""
    return repo.start_scan_run(source, total=total)


def heartbeat_scan(run_id: int) -> None:
    """Продлевает активный scan-run; завершённый запуск считается ошибкой."""
    if not repo.get_scan_run_by_id(run_id):
        raise LookupError("scan run not found")
    repo.touch_scan_run(run_id)


def finish_scan(run_id: int, stats: dict, error: str | None = None) -> None:
    """Закрывает scan-run; отсутствующий id считается ошибкой клиента."""
    if not repo.get_scan_run_by_id(run_id):
        raise LookupError("scan run not found")
    repo.finish_scan_run(run_id, stats, error=error)


def check_file(original_name: str, relative_path: str, sha256: str) -> dict:
    """Сообщает worker-у, нужно ли конвертировать файл и есть ли готовый PDF."""
    relative_path = _safe_relative(relative_path)
    original_name = _safe_name(original_name, relative_path)
    path_in_seafile = _path_in_seafile(relative_path)
    # Сравниваем с последним успешно обработанным хэшем для этого пути.
    last_sha = repo.get_last_processed_hash_for_path(original_name, path_in_seafile)
    row, local = _find_existing(path_in_seafile, sha256)
    changed = last_sha is None or last_sha != sha256
    return {
        "path_in_seafile": path_in_seafile,
        "changed": changed,
        "has_pdf": local is not None,
        "pdf_name": row.get("file_name") if row else None,
        "last_sha256": last_sha,
    }


def submit_file(
    *,
    run_id: int,
    original_name: str,
    relative_path: str,
    sha256: str,
    crc32: str,
    source_size: int,
    status: str,
    duration_ms: int = 0,
    error: str | None = None,
    file_created_at: str | None = None,
    pdf: FileStorage | None = None,
    source: FileStorage | None = None,
) -> dict:
    """Принимает результат одного файла и сохраняет его в БД и DOWNLOAD_DIR.

    Для changed office-файлов обязателен исходник; для skipped/failed файлов
    бинарные вложения не нужны.
    """
    if not repo.get_scan_run_by_id(run_id):
        raise LookupError("scan run not found")
    if status not in VALID_STATUSES:
        raise ValueError(f"unsupported status: {status}")
    if status != "failed" and not str(sha256 or "").strip():
        raise ValueError("sha256 is required")

    relative_path = _safe_relative(relative_path)
    original_name = _safe_name(original_name, relative_path)
    path_in_seafile = _path_in_seafile(relative_path)
    source_ext = PurePosixPath(original_name).suffix.lower()
    allowed = set(settings.allowed_extensions) | set(settings.source_extensions)
    if source_ext not in allowed:
        raise ValueError(f"unsupported extension: {source_ext}")

    # Проверяем изменение ещё раз на сервере: worker мог прислать устаревшие
    # данные, а решение о создании новой версии должно быть атомарным здесь.
    last_sha = repo.get_last_processed_hash_for_path(original_name, path_in_seafile)
    changed = last_sha is None or last_sha != sha256
    existing_row, existing_pdf = _find_existing(path_in_seafile, sha256)
    created_at = _clean_created_at(file_created_at)

    if status == "skipped":
        _record_conversion(
            source_path=relative_path,
            original_name=original_name,
            source_ext=source_ext,
            source_size=source_size,
            pdf_path=existing_pdf,
            status="skipped",
            error=None,
            duration_ms=duration_ms,
            sha256=sha256,
            crc32=crc32,
        )
        repo.add_scan_file(
            run_id,
            original_name,
            path_in_seafile,
            "skip",
            "skipped",
            pdf_name=existing_row.get("file_name") if existing_row else None,
        )
        return {
            "path_in_seafile": path_in_seafile,
            "status": "skipped",
            "action": "skip",
            "pdf_name": existing_row.get("file_name") if existing_row else None,
        }

    if status == "failed":
        # Ошибка фиксируется в истории, но не создаёт PDF/исходник и не
        # останавливает остальные файлы scan-прохода.
        _record_conversion(
            source_path=relative_path,
            original_name=original_name,
            source_ext=source_ext,
            source_size=source_size,
            pdf_path=None,
            status="failed",
            error=error,
            duration_ms=duration_ms,
            sha256=sha256,
            crc32=crc32,
        )
        repo.add_scan_file(
            run_id, original_name, path_in_seafile, "failed", "failed",
            error=error,
        )
        return {
            "path_in_seafile": path_in_seafile,
            "status": "failed",
            "action": "failed",
        }

    if pdf is None:
        raise ValueError("pdf upload is required")

    target_dir = _target_dir(relative_path)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    pdf_name = _target_pdf_name(original_name, ts)
    pdf_target = target_dir / pdf_name
    source_target: Path | None = None
    source_recorded = False
    processed_recorded = False
    version_num: int | None = None

    try:
        # Сначала сохраняем PDF: без него запись processed_file бессмысленна.
        _save_upload(pdf, pdf_target)

        if changed:
            version_num = repo.next_version_num(TEST_REPO_ID, path_in_seafile)
            source_target = target_dir / _target_source_name(original_name, version_num)
            # PDF сам является источником; для office-файлов worker обязан
            # прислать оригинал, иначе версия исходника будет неполной.
            if source_ext == ".pdf":
                shutil.copy2(pdf_target, source_target)
            elif source is not None:
                _save_upload(source, source_target)
            else:
                raise ValueError("source upload is required for changed files")

            source_file_id = repo.add_source_file(
                original_name=original_name,
                file_ext=source_ext,
                path_in_seafile=path_in_seafile,
                repo_id=TEST_REPO_ID,
                commit_id=f"test-{sha256[:12]}",
                version_num=version_num,
                local_path=source_target,
                file_size=source_target.stat().st_size,
                sha256=sha256,
                crc32=crc32,
                file_created_at=created_at,
            )
            source_recorded = True
            action = "add" if last_sha is None else "edit"
        else:
            action = "convert"
            sv = repo.find_source_version_for_processed(original_name, path_in_seafile, sha256=sha256)
            source_file_id = sv.get("id") if sv else None

        repo.add_processed_file(
            file_name=pdf_name,
            original_name=original_name,
            path_in_seafile=path_in_seafile,
            local_path=pdf_target,
            repo_id=TEST_REPO_ID,
            action=action,
            sha256=sha256,
            crc32=crc32,
            file_created_at=created_at,
            source_file_id=source_file_id,
        )
        processed_recorded = True

        _record_conversion(
            source_path=relative_path,
            original_name=original_name,
            source_ext=source_ext,
            source_size=source_size,
            pdf_path=pdf_target,
            status=status,
            error=None,
            duration_ms=duration_ms,
            sha256=sha256,
            crc32=crc32,
        )
        repo.add_scan_file(
            run_id,
            original_name,
            path_in_seafile,
            action,
            status,
            pdf_name=pdf_name,
        )
        return {
            "path_in_seafile": path_in_seafile,
            "status": status,
            "action": action,
            "pdf_name": pdf_name,
            "version_num": version_num,
        }
    except Exception:
        # Компенсируем частично созданные файлы: БД должна остаться
        # консистентной, если запись не удалась посередине.
        if not processed_recorded:
            pdf_target.unlink(missing_ok=True)
        if source_target and not source_recorded:
            source_target.unlink(missing_ok=True)
        raise
