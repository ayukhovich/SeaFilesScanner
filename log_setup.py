"""Единая настройка логов для контейнеров и локальных запусков."""
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from settings import settings

_configured = False
_log_stream = None


class _Tee:
    """Пишет stdout/stderr одновременно в консоль и в файл лога."""

    def __init__(self, *streams):
        """Запоминает потоки, в которые нужно дублировать вывод."""
        self.streams = streams

    def write(self, data):
        """Пишет строку во все потоки, игнорируя ошибки отдельного потока."""
        for stream in self.streams:
            try:
                stream.write(data)
                stream.flush()
            except Exception:
                pass
        return len(data)

    def flush(self):
        """Сбрасывает буферы всех потоков."""
        for stream in self.streams:
            try:
                stream.flush()
            except Exception:
                pass

    def isatty(self):
        """Не притворяемся терминалом, чтобы не включать TTY-режим."""
        return False

    def fileno(self):
        """Возвращает дескриптор основного потока."""
        return self.streams[0].fileno()

    @property
    def encoding(self):
        """Кодировка основного потока (по умолчанию UTF-8)."""
        return getattr(self.streams[0], "encoding", "utf-8")

    @property
    def errors(self):
        """Политика обработки ошибок кодирования."""
        return getattr(self.streams[0], "errors", "replace")

    @property
    def buffer(self):
        """Бинарный буфер основного потока, если он есть."""
        return getattr(self.streams[0], "buffer", None)


def _cleanup_old_logs(folder: Path, component: str) -> None:
    """Удаляет старые логи, оставляя log_max_files свежих."""
    files = sorted(
        folder.glob(f"{component}_*.log"),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    for old in files[settings.log_max_files:]:
        try:
            old.unlink()
        except OSError:
            pass


def _new_log(component: str):
    """Создаёт каталог и уникальный файл лога для текущего процесса."""
    folder = Path(settings.log_dir) / component
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_path = folder / f"{component}_{stamp}_{os.getpid()}.log"
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    return folder, log_path, stream


def setup_logging(component: str) -> Path:
    """Создаёт уникальный лог на запуск и дублирует stdout/stderr в него."""
    global _configured, _log_stream
    if _configured:
        return Path(getattr(_log_stream, "name", ""))

    folder, log_path, _log_stream = _new_log(component)

    original_stdout = sys.stdout
    original_stderr = sys.stderr
    sys.stdout = _Tee(original_stdout, _log_stream)
    sys.stderr = _Tee(original_stderr, _log_stream)

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )
    _cleanup_old_logs(folder, component)
    _configured = True
    logging.getLogger(__name__).info("Лог-файл: %s", log_path)
    return log_path


def rotate_log(component: str) -> Path:
    """Открывает новый файл лога для очередного запуска импорта."""
    global _log_stream
    if not _configured:
        return setup_logging(component)

    folder, log_path, new_stream = _new_log(component)
    old_stream = _log_stream
    _log_stream = new_stream

    if isinstance(sys.stdout, _Tee):
        sys.stdout.streams = (sys.stdout.streams[0], new_stream)
    if isinstance(sys.stderr, _Tee):
        sys.stderr.streams = (sys.stderr.streams[0], new_stream)

    if old_stream:
        try:
            old_stream.close()
        except OSError:
            pass

    _cleanup_old_logs(folder, component)
    logging.getLogger(__name__).info("Новый лог-файл: %s", log_path)
    return log_path
