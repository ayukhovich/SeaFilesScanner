"""Удалённый scan worker: конвертирует файлы локально и выгружает результат в REST."""
import binascii
import hashlib
import logging
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from clients.rest_client import RESTClient, RESTError
from core.services.conversion import convert_to_pdf
from settings import settings

logger = logging.getLogger(__name__)


def file_sha256(path: Path) -> str:
    """Считает SHA-256 потоково, не загружая большой файл в память."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_crc32(path: Path) -> str:
    """Считает CRC32 в том же формате, что и серверная часть."""
    crc = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            crc = binascii.crc32(chunk, crc)
    return f"{crc & 0xFFFFFFFF:08x}"


def _file_created_at(path: Path) -> str:
    """Возвращает дату создания файла; на Linux использует ctime/mtime."""
    stat = path.stat()
    ts = getattr(stat, "st_birthtime", None)
    if ts is None:
        ts = stat.st_ctime if hasattr(stat, "st_ctime") else stat.st_mtime
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _collect_files() -> list[Path]:
    """Собирает PDF и исходники из INPUT_FOLDER согласно настройкам scan."""
    root = Path(settings.input_folder).resolve()
    if not root.exists():
        logger.error("INPUT_FOLDER does not exist: %s", root)
        return []
    pattern = "**/*" if settings.test_include_subdirs else "*"
    # PDF нужны для повторной отправки/копирования, source_extensions — для
    # конвертации и версионирования исходников.
    extensions = set(settings.source_extensions) | {".pdf"}
    return sorted(
        path
        for path in root.glob(pattern)
        if path.is_file() and path.suffix.lower() in extensions
    )


def _relative_path(path: Path) -> str:
    """Путь относительно INPUT_FOLDER в POSIX-формате для REST и БД."""
    root = Path(settings.input_folder).resolve()
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.name


def _duration_ms(started: datetime) -> int:
    """Длительность операции в миллисекундах для статистики scan."""
    return int((datetime.now() - started).total_seconds() * 1000)


HEARTBEAT_INTERVAL_SEC = 30


def _start_heartbeat(run_id: int) -> tuple[threading.Event, threading.Thread]:
    """Запускает фоновый heartbeat, чтобы REST не счёл долгий scan зависшим."""
    stop = threading.Event()

    def loop() -> None:
        client = RESTClient(timeout=15)
        try:
            while not stop.wait(HEARTBEAT_INTERVAL_SEC):
                try:
                    client.scan_heartbeat(run_id)
                except Exception:
                    logger.debug(
                        "Scan heartbeat failed for run %s", run_id, exc_info=True
                    )
        finally:
            client.close()

    thread = threading.Thread(
        target=loop, name=f"scan-heartbeat-{run_id}", daemon=True
    )
    thread.start()
    return stop, thread


def run_scan(source: str = "remote") -> dict:
    """Выполняет один проход scan и возвращает счётчики по файлам.

    Ошибка отдельного файла не прерывает весь проход; прерываются только
    сетевые ошибки, из-за которых продолжение не имеет смысла.
    """
    files = _collect_files()
    stats = {
        "total": len(files),
        "success": 0,
        "failed": 0,
        "skipped": 0,
        "copied": 0,
    }
    timeout = max(30, settings.scan_upload_timeout_sec)
    client = RESTClient(timeout=timeout)
    run_id: int | None = None
    heartbeat_stop: threading.Event | None = None
    heartbeat_thread: threading.Thread | None = None
    error: str | None = None

    try:
        # Сервер создаёт run заранее, чтобы даже пустой проход попал в историю.
        run_id = client.scan_start(source, total=len(files))
        heartbeat_stop, heartbeat_thread = _start_heartbeat(run_id)
        logger.info("Remote scan run %s started (%s files)", run_id, len(files))

        # PDF-временные файлы живут только до конца прохода.
        with tempfile.TemporaryDirectory(prefix="seafiles-scan-") as temp_dir:
            temp_root = Path(temp_dir)
            for index, src in enumerate(files, start=1):
                relative_path = _relative_path(src)
                original_name = src.name
                logger.info("[%s/%s] %s", index, len(files), relative_path)

                try:
                    sha256 = file_sha256(src)
                    crc32 = file_crc32(src)
                    created_at = _file_created_at(src)
                    source_size = src.stat().st_size
                except Exception as exc:
                    logger.exception("Could not read %s", relative_path)
                    try:
                        client.scan_submit(
                            run_id=run_id,
                            original_name=original_name,
                            relative_path=relative_path,
                            sha256="",
                            crc32="",
                            source_size=0,
                            status="failed",
                            error=str(exc),
                            timeout=timeout,
                        )
                    except RESTError:
                        logger.exception("Could not record failed file")
                    stats["failed"] += 1
                    continue

                # Сервер решает, изменился ли файл, и есть ли уже готовый PDF.
                # Неизменённый файл с PDF отмечаем как skipped без конвертации.
                check = client.scan_check(original_name, relative_path, sha256)
                if not check.get("changed") and check.get("has_pdf"):
                    client.scan_submit(
                        run_id=run_id,
                        original_name=original_name,
                        relative_path=relative_path,
                        sha256=sha256,
                        crc32=crc32,
                        source_size=source_size,
                        status="skipped",
                        file_created_at=created_at,
                        timeout=timeout,
                    )
                    stats["skipped"] += 1
                    continue

                # Уникальный префикс не даёт PDF-файлам с одинаковыми именами
                # из разных подкаталогов перезаписать друг друга.
                started = datetime.now()
                temp_pdf = temp_root / f"{index}_{src.stem}.pdf"
                ext = src.suffix.lower()
                try:
                    if ext == ".pdf":
                        shutil.copy2(src, temp_pdf)
                        status = "copied"
                    else:
                        if not convert_to_pdf(src, temp_pdf):
                            raise RuntimeError("convert_to_pdf returned False")
                        status = "success"
                except Exception as exc:
                    logger.exception("Conversion failed for %s", relative_path)
                    try:
                        client.scan_submit(
                            run_id=run_id,
                            original_name=original_name,
                            relative_path=relative_path,
                            sha256=sha256,
                            crc32=crc32,
                            source_size=source_size,
                            status="failed",
                            duration_ms=_duration_ms(started),
                            error=str(exc),
                            file_created_at=created_at,
                            timeout=timeout,
                        )
                    except RESTError:
                        logger.exception("Could not record failed file")
                    stats["failed"] += 1
                    continue

                # Исходник нужен серверу только для изменившегося office-файла:
                # PDF на сервере используется и как источник, и как результат.
                upload_source = src if check.get("changed") and ext != ".pdf" else None
                try:
                    client.scan_submit(
                        run_id=run_id,
                        original_name=original_name,
                        relative_path=relative_path,
                        sha256=sha256,
                        crc32=crc32,
                        source_size=source_size,
                        status=status,
                        duration_ms=_duration_ms(started),
                        file_created_at=created_at,
                        pdf_path=temp_pdf,
                        source_path=upload_source,
                        timeout=timeout,
                    )
                    stats[status] += 1
                except RESTError as exc:
                    logger.error("Upload failed for %s: %s", relative_path, exc)
                    stats["failed"] += 1
                    # status == 0 означает сетевую ошибку/недоступный REST:
                    # остальные файлы отправлять бессмысленно, прерываем проход.
                    if exc.status == 0:
                        raise
    except Exception as exc:
        error = str(exc)
        logger.exception("Remote scan failed")
        raise
    finally:
        # Сначала гасим heartbeat, иначе он может продлить уже закрытый run
        # или обратиться к закрытому HTTP-клиенту.
        if heartbeat_stop is not None:
            heartbeat_stop.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=10)
        # Завершаем run даже при исключении, чтобы он не остался «висящим».
        if run_id is not None:
            try:
                client.scan_finish(run_id, stats, error=error)
                logger.info("Remote scan %s finished: %s", run_id, stats)
            except Exception:
                logger.exception("Could not finish remote scan run %s", run_id)
        client.close()

    return stats
