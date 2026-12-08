"""
Тестовый конвертер.

Логика:
- Читает INPUT_FOLDER (settings.input_folder) рекурсивно.
- Сохраняет относительный путь из INPUT_FOLDER в DOWNLOAD_DIR.
- SHA-256 + CRC32:
    * хэш совпал и PDF уже есть в БД → skip (без конвертации, без новой версии);
    * хэш совпал, но PDF нет → конвертация впервые, БЕЗ новой версии;
    * хэш отличается → конвертация, новая версия (stem_vN.ext), PDF с timestamp.
- НЕ обращается к Seafile / Telegram / Email.
"""
import binascii
import hashlib
import logging
import shutil
from datetime import datetime
from pathlib import Path

from settings import settings, resolve_local_path
from converter import convert_to_pdf
from database import (
    init_db,
    get_db,
    add_processed_file,
    add_source_file,
    next_version_num,
    get_file_created_at,
    start_scan_run,
    finish_scan_run,
    add_scan_file,
)

logger = logging.getLogger(__name__)

TEST_SOURCE_EXTS = {".docx", ".doc", ".xlsx", ".xls"}
TEST_PDF_EXTS = {".pdf"}
TEST_REPO_ID = "test-repo"


# ============================================================
# 1. Хэши
# ============================================================
def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def file_crc32(path: Path) -> str:
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            crc = binascii.crc32(chunk, crc)
    return f"{crc & 0xFFFFFFFF:08x}"


# ============================================================
# 2. Пути
# ============================================================
def _relative_path(src: Path) -> Path:
    """Относительный путь src внутри INPUT_FOLDER."""
    try:
        return src.relative_to(settings.input_folder)
    except ValueError:
        return Path(src.name)


def _target_dir_for(src: Path) -> Path:
    """downloads/<rel.parent>/ — повторяет дерево INPUT_FOLDER."""
    rel = _relative_path(src)
    target_dir = settings.download_dir / rel.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def _target_pdf_path(src: Path, ts_run: str) -> Path:
    ext = src.suffix.lstrip(".").lower()
    return _target_dir_for(src) / f"{ts_run}_{src.stem}_{ext}.pdf"


def _target_versioned_path(src: Path, version_num: int) -> Path:
    return _target_dir_for(src) / f"{src.stem}_v{version_num}{src.suffix}"


def _path_in_seafile(src: Path) -> str:
    """Уникальный ключ для БД: /test/<rel.as_posix()>."""
    return f"/test/{_relative_path(src).as_posix()}"


# ============================================================
# 3. Сбор файлов из INPUT_FOLDER
# ============================================================
def _collect_input_files() -> list[Path]:
    root = settings.input_folder
    if not root.exists():
        logger.error(f"❌ INPUT_FOLDER не существует: {root}")
        return []

    pattern = "**/*" if settings.test_include_subdirs else "*"
    return sorted(
        p for p in root.glob(pattern)
        if p.is_file() and p.suffix.lower() in (TEST_SOURCE_EXTS | TEST_PDF_EXTS)
    )


# ============================================================
# 4. Хэш последней записи в БД
# ============================================================
def _get_last_hash(original_name: str, path_in_seafile: str) -> str | None:
    with get_db() as conn:
        row = conn.execute("""
            SELECT sha256 FROM processed_files
            WHERE original_name = ? AND path_in_seafile = ?
            ORDER BY id DESC LIMIT 1
        """, (original_name, path_in_seafile)).fetchone()
        return row["sha256"] if row and row["sha256"] else None


# ============================================================
# 5. Поиск уже существующего PDF
# ============================================================
def _find_existing_pdf(src: Path, sha256: str) -> Path | None:
    """
    Ищет уже существующий PDF для файла:
    1. По path_in_seafile + sha256 (самый надёжный).
    2. По path_in_seafile (последняя запись).
    3. По original_name (fallback).
    Возвращает путь или None.
    """
    pin = _path_in_seafile(src)

    with get_db() as conn:
        # 1. path_in_seafile + sha256
        row = conn.execute("""
            SELECT local_path FROM processed_files
            WHERE path_in_seafile = ? AND sha256 = ?
            ORDER BY id DESC LIMIT 1
        """, (pin, sha256)).fetchone()
        local = resolve_local_path(row["local_path"]) if row else None
        if local and local.exists():
            return local

        # 2. path_in_seafile
        row = conn.execute("""
            SELECT local_path FROM processed_files
            WHERE path_in_seafile = ?
            ORDER BY id DESC LIMIT 1
        """, (pin,)).fetchone()
        local = resolve_local_path(row["local_path"]) if row else None
        if local and local.exists():
            return local

        # 3. original_name
        row = conn.execute("""
            SELECT local_path FROM processed_files
            WHERE original_name = ?
            ORDER BY id DESC LIMIT 1
        """, (src.name,)).fetchone()

    local = resolve_local_path(row["local_path"]) if row else None
    if local and local.exists():
        return local
    return None


# ============================================================
# 6. Сохранение версии исходника
# ============================================================
def _save_versioned_source(src: Path, version_num: int) -> Path:
    versioned = _target_versioned_path(src, version_num)
    try:
        shutil.copy2(src, versioned)
        logger.info(f"📎 Версия исходника: {versioned.relative_to(settings.download_dir)}")
        return versioned
    except Exception as e:
        logger.warning(f"Не удалось сохранить версию {versioned.name}: {e}")
        return src


# ============================================================
# 7. Запись в test_conversions
# ============================================================
def _save_test_record(src: Path, out_pdf: Path | None, status: str,
                      error: str | None, duration_ms: int,
                      sha256: str, crc32: str,
                      run_id: int | None = None,
                      action: str | None = None) -> None:
    try:
        pdf_size = out_pdf.stat().st_size if out_pdf and out_pdf.exists() else 0
        pdf_exists = bool(out_pdf and out_pdf.exists())
        with get_db() as conn:
            conn.execute("""
                INSERT INTO test_conversions
                (source_path, source_name, source_ext, source_size,
                 pdf_path, pdf_size, status, error, duration_ms, sha256, crc32)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                str(src), src.name, src.suffix.lower(), src.stat().st_size,
                str(out_pdf) if pdf_exists else None,
                pdf_size, status, error, duration_ms, sha256, crc32,
            ))
        if run_id:
            add_scan_file(
                run_id, src.name, _path_in_seafile(src),
                action or status, status,
                pdf_name=out_pdf.name if pdf_exists else None,
                error=error,
            )
    except Exception as e:
        logger.error(f"Ошибка записи в test_conversions: {e}")


# ============================================================
# 8. Основная функция
# ============================================================
def run_test_conversion(source: str = "manual") -> dict:
    init_db()
    run_id = start_scan_run(source)

    if not settings.libreoffice_available():
        print(f"⚠️  LibreOffice не найден: {settings.libreoffice_bin}")
        print("   Word может сконвертироваться через docx2pdf, Excel — нет.\n")

    files = _collect_input_files()
    total = len(files)

    stats = {
        "total": total,
        "success": 0,
        "failed": 0,
        "skipped": 0,
        "copied": 0,
    }

    print("=" * 70)
    print(f"📂 INPUT_FOLDER : {settings.input_folder.resolve()}")
    print(f"📂 DOWNLOAD_DIR : {settings.download_dir.resolve()}")
    print(f"📄 LibreOffice  : {settings.libreoffice_bin}")
    print(f"📊 Найдено файлов: {total}")
    print("=" * 70)

    if total == 0:
        print(f"❌ В {settings.input_folder} нет подходящих файлов.")
        print(f"   Поддерживаются: {', '.join(sorted(TEST_SOURCE_EXTS | TEST_PDF_EXTS))}")
        finish_scan_run(run_id, stats, status="empty")
        return stats

    ts_run = datetime.now().strftime("%Y%m%d_%H%M%S")
    added = []

    for idx, src in enumerate(files, start=1):
        rel = _relative_path(src)
        print(f"\n[{idx}/{total}] 📄 {rel}")

        started = datetime.now()
        ext = src.suffix.lower()
        pin = _path_in_seafile(src)

        # ---- хэши ----
        try:
            sha256 = file_sha256(src)
            crc32 = file_crc32(src)
        except Exception as e:
            print(f"   ❌ Не удалось посчитать хэш: {e}")
            stats["failed"] += 1
            _save_test_record(src, None, "failed", str(e), 0, "", "",
                              run_id=run_id, action="failed")
            added.append((str(rel), "-", "failed", str(e)))
            continue

        last_hash = _get_last_hash(src.name, pin)
        changed = (last_hash is None or last_hash != sha256)

        print(f"   sha256={sha256[:12]}…  crc32={crc32}")
        if last_hash:
            print(f"   last  ={last_hash[:12]}…  →  "
                  f"{'🔄 изменён' if changed else '⏭ не изменён'}")

        # ================================================
        # PDF: копируем как есть
        # ================================================
        if ext in TEST_PDF_EXTS:
            if not changed:
                existing = _find_existing_pdf(src, sha256)
                if existing and existing.exists():
                    print(f"   ⏭ PDF уже есть → {existing.relative_to(settings.download_dir)}")
                    stats["skipped"] += 1
                    _save_test_record(src, existing, "skipped", None, 0,
                                      sha256, crc32, run_id=run_id,
                                      action="skip")
                    added.append((str(rel),
                                  str(existing.relative_to(settings.download_dir)),
                                  "skipped", ""))
                    continue
                print(f"   ⚠️ не изменён, но PDF отсутствует — копирую впервые")
                is_new_version = False
            else:
                is_new_version = True

            out_pdf = _target_dir_for(src) / f"{ts_run}_{src.name}"

            try:
                shutil.copy2(src, out_pdf)

                if is_new_version:
                    version_num = next_version_num(TEST_REPO_ID, pin)
                    versioned_src = _save_versioned_source(src, version_num)
                    add_source_file(
                        original_name=src.name, file_ext=ext,
                        path_in_seafile=pin, repo_id=TEST_REPO_ID,
                        commit_id=f"test-{sha256[:12]}", version_num=version_num,
                        local_path=versioned_src,
                        file_size=versioned_src.stat().st_size,
                        sha256=sha256, crc32=crc32,
                        file_created_at=get_file_created_at(versioned_src),
                    )
                else:
                    version_num = None

                action = ("add" if last_hash is None
                          else ("edit" if is_new_version else "convert"))
                add_processed_file(
                    file_name=out_pdf.name, original_name=src.name,
                    path_in_seafile=pin, local_path=out_pdf,
                    repo_id=TEST_REPO_ID,
                    action=action,
                    sha256=sha256, crc32=crc32,
                    file_created_at=get_file_created_at(out_pdf),
                )

                duration = int((datetime.now() - started).total_seconds() * 1000)
                stats["copied"] += 1
                ver_label = f"v{version_num}" if version_num else "без версии"
                print(f"   📄 скопирован → {out_pdf.relative_to(settings.download_dir)} "
                      f"({ver_label}, {duration} ms)")
                _save_test_record(src, out_pdf, "copied", None, duration,
                                  sha256, crc32, run_id=run_id, action=action)
                added.append((str(rel),
                              str(out_pdf.relative_to(settings.download_dir)),
                              "copied", ""))
            except Exception as e:
                stats["failed"] += 1
                print(f"   ❌ {e}")
                _save_test_record(src, out_pdf, "failed", str(e), 0,
                                  sha256, crc32, run_id=run_id,
                                  action="failed")
                added.append((str(rel), "-", "failed", str(e)))
            continue

        # ================================================
        # DOCX/XLSX: конвертируем
        # ================================================
        if not changed:
            existing = _find_existing_pdf(src, sha256)
            if existing and existing.exists():
                print(f"   ⏭ PDF уже есть → {existing.relative_to(settings.download_dir)}")
                stats["skipped"] += 1
                _save_test_record(src, existing, "skipped", None, 0,
                                  sha256, crc32, run_id=run_id,
                                  action="skip")
                added.append((str(rel),
                              str(existing.relative_to(settings.download_dir)),
                              "skipped", ""))
                continue
            print(f"   ⚠️ не изменён, но PDF отсутствует — конвертирую впервые")
            is_new_version = False
        else:
            is_new_version = True

        out_pdf = _target_pdf_path(src, ts_run)

        try:
            print(f"   🔄 конвертирую в PDF...")
            ok = convert_to_pdf(src, out_pdf)
            duration = int((datetime.now() - started).total_seconds() * 1000)

            if ok and out_pdf.exists() and out_pdf.stat().st_size > 0:
                if is_new_version:
                    version_num = next_version_num(TEST_REPO_ID, pin)
                    versioned_src = _save_versioned_source(src, version_num)
                    add_source_file(
                        original_name=src.name, file_ext=ext,
                        path_in_seafile=pin, repo_id=TEST_REPO_ID,
                        commit_id=f"test-{sha256[:12]}", version_num=version_num,
                        local_path=versioned_src,
                        file_size=versioned_src.stat().st_size,
                        sha256=sha256, crc32=crc32,
                        file_created_at=get_file_created_at(versioned_src),
                    )
                else:
                    version_num = None

                action = ("add" if last_hash is None
                          else ("edit" if is_new_version else "convert"))
                add_processed_file(
                    file_name=out_pdf.name, original_name=src.name,
                    path_in_seafile=pin, local_path=out_pdf,
                    repo_id=TEST_REPO_ID,
                    action=action,
                    sha256=sha256, crc32=crc32,
                    file_created_at=get_file_created_at(out_pdf),
                )

                stats["success"] += 1
                ver_label = f"v{version_num}" if version_num else "без версии"
                print(f"   ✅ конвертирован → {out_pdf.relative_to(settings.download_dir)} "
                      f"({ver_label}, {duration} ms)")
                _save_test_record(src, out_pdf, "success", None, duration,
                                  sha256, crc32, run_id=run_id, action=action)
                added.append((str(rel),
                              str(out_pdf.relative_to(settings.download_dir)),
                              "success", ""))
            else:
                stats["failed"] += 1
                print(f"   ❌ конвертация не удалась")
                _save_test_record(src, out_pdf, "failed",
                                  "convert_to_pdf вернул False", duration,
                                  sha256, crc32, run_id=run_id,
                                  action="failed")
                added.append((str(rel), "-", "failed", "convert_to_pdf False"))
        except Exception as e:
            stats["failed"] += 1
            print(f"   ❌ {e}")
            _save_test_record(src, out_pdf, "failed", str(e), 0,
                              sha256, crc32, run_id=run_id,
                              action="failed")
            added.append((str(rel), "-", "failed", str(e)))

    # ---------- Итоговая таблица ----------
    print("\n" + "=" * 70)
    print("📊 ИТОГО")
    print("=" * 70)
    print(f"{'Файл (относительно INPUT)':<40} {'Результат':<28} {'Статус':<8}")
    print("-" * 70)
    for src_name, pdf_name, status, err in added:
        s = {"success": "✅", "copied": "📄",
             "skipped": "⏭", "failed": "❌"}.get(status, status)
        print(f"{src_name[:38]:<40} {pdf_name[:26]:<28} {s}")
    print("-" * 70)
    print(f"Всего: {stats['total']}  |  "
          f"✅ {stats['success']}  |  "
          f"📄 {stats['copied']}  |  "
          f"⏭ {stats['skipped']}  |  "
          f"❌ {stats['failed']}")

    stats["generated"] = 0
    finish_scan_run(run_id, stats)
    return stats


# ============================================================
# 9. Статистика test_conversions
# ============================================================
def get_test_stats(limit: int = 50) -> list:
    init_db()
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM test_conversions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()