"""Один проход удалённого сканирования с загрузкой результатов в REST."""
import logging

from log_setup import setup_logging
from scan.worker import run_scan

logger = logging.getLogger(__name__)


def main() -> int:
    """Запускает scan worker один раз; код 1 при ошибках файлов."""
    setup_logging("scan-once")
    logger.info("Remote scan started")
    try:
        stats = run_scan(source="scan-once")
    except Exception:
        logger.exception("Remote scan failed")
        return 1
    logger.info("Remote scan finished: %s", stats)
    return 0 if stats.get("failed", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
