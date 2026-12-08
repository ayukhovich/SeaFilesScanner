"""Пакетный импорт INPUT_FOLDER в DOWNLOAD_DIR и SQLite.

Неизменённый SHA-256 пропускается; изменённый файл получает новую версию
``stem_vN.ext`` и PDF с timestamp. Модуль не обращается к Seafile/Telegram/Email.
"""
import binascii
import hashlib
import logging
import shutil
from datetime import datetime
from pathlib import Path

from core import repo
from core.db import get_file_created_at, init_db
from core.services.conversion import convert_to_pdf
from core.services.storage import resolve_local_path
from settings import settings

logger = logging.getLogger(__name__)

# Импорт использует те же расширения и виртуальный repo_id, что и scan worker.
TEST_SOURCE_EXTS = {
    ".docx", ".doc", ".xlsx", ".xls",
    ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp",
}
TEST_PDF_EXTS = {".pdf"}
TEST_REPO_ID = "test-repo"


def file_sha256(path: Path) -> str:
    """Потоково считает SHA-256 файла."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_crc32(path: Path) -> str:
    """Потоково считает CRC32 в hex-формате."""
    crc = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            crc = binascii.crc32(chunk, crc)
    return f"{crc & 0xFFFFFFFF:08x}"


def _relative_path(src: Path) -> Path:
    """Путь относительно INPUT_FOLDER; внешний файл сводится к имени."""
    try:
        return src.relative_to(settings.input_folder)
    except ValueError:
        return Path(src.name)


def _target_dir_for(src: Path) -> Path:
    """Повторяет структуру подкаталогов INPUT_FOLDER внутри DOWNLOAD_DIR."""
    target_dir = settings.download_dir / _relative_path(src).parent
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def _target_pdf_path(src: Path, ts_run: str) -> Path:
    """Имя PDF с общим timestamp запуска импорта."""
    ext = src.suffix.lstrip(".").lower()
    return _target_dir_for(src) / f"{ts_run}_{src.stem}_{ext}.pdf"


def _target_versioned_path(src: Path, version_num: int) -> Path:
    """Путь для очередной версии исходника."""
    return _target_dir_for(src) / f"{src.stem}_v{version_num}{src.suffix}"


def _path_in_seafile(src: Path) -> str:
    """Стабильный ключ импортированного файла в таблицах."""
    return f"/test/{_relative_path(src).as_posix()}"


def _collect_input_files() -> list[Path]:
    """Собирает PDF и офисные файлы для импорта."""
    root = settings.input_folder
    if not root.exists():
        logger.error("INPUT_FOLDER does not exist: %s", root)
        return []

    pattern = "**/*" if settings.test_include_subdirs else "*"
    return sorted(
        path
        for path in root.glob(pattern)
        if path.is_file()
        and path.suffix.lower() in (TEST_SOURCE_EXTS | TEST_PDF_EXTS)
    )


def _get_last_hash(original_name: str, path_in_seafile: str) -> str | None:
    """Хэш последней успешной обработки для проверки изменений."""
    return repo.get_last_processed_hash_for_path(original_name, path_in_seafile)


def _find_existing_pdf(src: Path, sha256: str) -> Path | None:
    """Ищет существующий PDF по хэшу, пути и, в последнюю очередь, по имени."""
    pin = _path_in_seafile(src)

    row = repo.find_processed_pdf(pin, sha256=sha256)
    local = resolve_local_path(row["local_path"]) if row else None
    if local and local.exists():
        return local

    row = repo.find_processed_pdf(pin)
    local = resolve_local_path(row["local_path"]) if row else None
    if local and local.exists():
        return local

    row = repo.find_processed_by_name(src.name)
    local = resolve_local_path(row["local_path"]) if row else None
    if local and local.exists():
        return local
    return None


def _save_versioned_source(src: Path, version_num: int) -> Path:
    """Копирует исходник в versioned-файл; при ошибке оставляет оригинал."""
    versioned = _target_versioned_path(src, version_num)
    try:
        shutil.copy2(src, versioned)
        logger.info(
            "Saved source version: %s",
            versioned.relative_to(settings.download_dir),
        )
        return versioned
    except Exception as exc:
        logger.warning("Could not save version %s: %s", versioned.name, exc)
        return src


def _save_test_record(
    src: Path,
    out_pdf: Path | None,
    status: str,
    error: str | None,
    duration_ms: int,
    sha256: str,
    crc32: str,
    run_id: int | None = None,
    action: str | None = None,
) -> None:
    """Пишет историю конвертации и строку scan_files для ручного импорта."""
    try:
        pdf_size = out_pdf.stat().st_size if out_pdf and out_pdf.exists() else 0
        pdf_exists = bool(out_pdf and out_pdf.exists())
        repo.add_test_conversion(
            source_path=str(src),
            source_name=src.name,
            source_ext=src.suffix.lower(),
            source_size=src.stat().st_size,
            pdf_path=str(out_pdf) if pdf_exists else None,
            pdf_size=pdf_size,
            status=status,
            error=error,
            duration_ms=duration_ms,
            sha256=sha256,
            crc32=crc32,
        )
        if run_id:
            repo.add_scan_file(
                run_id,
                src.name,
                _path_in_seafile(src),
                action or status,
                status,
                pdf_name=out_pdf.name if pdf_exists else None,
                error=error,
            )
    except Exception as exc:
        logger.error("test_conversions write failed: %s", exc)


def run_test_conversion(source: str = "manual") -> dict:
    """Импортирует INPUT_FOLDER и возвращает статистику по файлам."""
    init_db()
    files = _collect_input_files()
    total = len(files)
    run_id = repo.start_scan_run(source, total=total)

    if not settings.libreoffice_available():
        logger.warning(
            "LibreOffice not found: %s (Excel conversion will fail)",
            settings.libreoffice_bin,
        )

    stats = {
        "total": total,
        "success": 0,
        "failed": 0,
        "skipped": 0,
        "copied": 0,
    }

    if total == 0:
        logger.warning("No matching files in %s", settings.input_folder)
        repo.finish_scan_run(run_id, stats, status="empty")
        return stats

    ts_run = datetime.now().strftime("%Y%m%d_%H%M%S")

    for index, src in enumerate(files, start=1):
        rel = _relative_path(src)
        started = datetime.now()
        ext = src.suffix.lower()
        pin = _path_in_seafile(src)
        logger.info("[%s/%s] %s", index, total, rel)

        try:
            sha256 = file_sha256(src)
            crc32 = file_crc32(src)
        except Exception as exc:
            stats["failed"] += 1
            _save_test_record(
                src, None, "failed", str(exc), 0, "", "", run_id=run_id,
                action="failed",
            )
            continue

        # Изменение определяется по хэшу последней успешной записи.
        last_hash = _get_last_hash(src.name, pin)
        changed = last_hash is None or last_hash != sha256

        # PDF не конвертируем: просто копируем и версионируем как источник.
        if ext in TEST_PDF_EXTS:
            if not changed:
                existing = _find_existing_pdf(src, sha256)
                if existing and existing.exists():
                    stats["skipped"] += 1
                    _save_test_record(
                        src, existing, "skipped", None, 0, sha256, crc32,
                        run_id=run_id, action="skip",
                    )
                    continue
                is_new_version = False
            else:
                is_new_version = True

            out_pdf = _target_dir_for(src) / f"{ts_run}_{src.name}"
            try:
                shutil.copy2(src, out_pdf)

                source_file_id = None
                if is_new_version:
                    version_num = repo.next_version_num(TEST_REPO_ID, pin)
                    versioned_src = _save_versioned_source(src, version_num)
                    source_file_id = repo.add_source_file(
                        original_name=src.name,
                        file_ext=ext,
                        path_in_seafile=pin,
                        repo_id=TEST_REPO_ID,
                        commit_id=f"test-{sha256[:12]}",
                        version_num=version_num,
                        local_path=versioned_src,
                        file_size=versioned_src.stat().st_size,
                        sha256=sha256,
                        crc32=crc32,
                        file_created_at=get_file_created_at(versioned_src),
                    )
                else:
                    version_num = None
                    sv = repo.find_source_version_for_processed(src.name, pin, sha256=sha256)
                    source_file_id = sv.get("id") if sv else None

                action = (
                    "add" if last_hash is None
                    else ("edit" if is_new_version else "convert")
                )
                repo.add_processed_file(
                    file_name=out_pdf.name,
                    original_name=src.name,
                    path_in_seafile=pin,
                    local_path=out_pdf,
                    repo_id=TEST_REPO_ID,
                    action=action,
                    sha256=sha256,
                    crc32=crc32,
                    file_created_at=get_file_created_at(out_pdf),
                    source_file_id=source_file_id,
                )

                duration = int((datetime.now() - started).total_seconds() * 1000)
                stats["copied"] += 1
                _save_test_record(
                    src, out_pdf, "copied", None, duration, sha256, crc32,
                    run_id=run_id, action=action,
                )
            except Exception as exc:
                stats["failed"] += 1
                _save_test_record(
                    src, out_pdf, "failed", str(exc), 0, sha256, crc32,
                    run_id=run_id, action="failed",
                )
            continue

        # Office-файл без изменений и с готовым PDF не конвертируем повторно.
        if not changed:
            existing = _find_existing_pdf(src, sha256)
            if existing and existing.exists():
                stats["skipped"] += 1
                _save_test_record(
                    src, existing, "skipped", None, 0, sha256, crc32,
                    run_id=run_id, action="skip",
                )
                continue
            is_new_version = False
        else:
            is_new_version = True

        # Для изменённого office-файла создаём PDF и новую версию исходника.
        out_pdf = _target_pdf_path(src, ts_run)
        try:
            ok = convert_to_pdf(src, out_pdf)
            duration = int((datetime.now() - started).total_seconds() * 1000)

            if ok and out_pdf.exists() and out_pdf.stat().st_size > 0:
                source_file_id = None
                if is_new_version:
                    version_num = repo.next_version_num(TEST_REPO_ID, pin)
                    versioned_src = _save_versioned_source(src, version_num)
                    source_file_id = repo.add_source_file(
                        original_name=src.name,
                        file_ext=ext,
                        path_in_seafile=pin,
                        repo_id=TEST_REPO_ID,
                        commit_id=f"test-{sha256[:12]}",
                        version_num=version_num,
                        local_path=versioned_src,
                        file_size=versioned_src.stat().st_size,
                        sha256=sha256,
                        crc32=crc32,
                        file_created_at=get_file_created_at(versioned_src),
                    )
                else:
                    version_num = None
                    sv = repo.find_source_version_for_processed(src.name, pin, sha256=sha256)
                    source_file_id = sv.get("id") if sv else None

                action = (
                    "add" if last_hash is None
                    else ("edit" if is_new_version else "convert")
                )
                repo.add_processed_file(
                    file_name=out_pdf.name,
                    original_name=src.name,
                    path_in_seafile=pin,
                    local_path=out_pdf,
                    repo_id=TEST_REPO_ID,
                    action=action,
                    sha256=sha256,
                    crc32=crc32,
                    file_created_at=get_file_created_at(out_pdf),
                    source_file_id=source_file_id,
                )

                stats["success"] += 1
                _save_test_record(
                    src, out_pdf, "success", None, duration, sha256, crc32,
                    run_id=run_id, action=action,
                )
            else:
                stats["failed"] += 1
                _save_test_record(
                    src, out_pdf, "failed", "convert_to_pdf returned False",
                    duration, sha256, crc32, run_id=run_id, action="failed",
                )
        except Exception as exc:
            stats["failed"] += 1
            _save_test_record(
                src, out_pdf, "failed", str(exc), 0, sha256, crc32,
                run_id=run_id, action="failed",
            )

    stats["generated"] = 0
    repo.finish_scan_run(run_id, stats)
    return stats


def get_test_stats(limit: int = 50) -> list[dict]:
    """Последние записи импорта для API/UI."""
    init_db()
    return repo.get_test_stats(limit)
