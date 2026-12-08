"""Добавочный импорт каждые N минут (по умолчанию 30)."""
import logging
import time

from log_setup import rotate_log, setup_logging
from settings import settings
from test_converter import run_test_conversion

logger = logging.getLogger(__name__)


def main() -> None:
    setup_logging("incremental")
    interval = max(1, settings.import_interval_minutes)
    logger.info("Старт добавочного импорта, интервал %s мин", interval)

    while True:
        time.sleep(interval * 60)
        rotate_log("incremental")
        try:
            stats = run_test_conversion(source="incremental")
            logger.info("Добавочный импорт завершён: %s", stats)
        except Exception:
            logger.exception("Ошибка добавочного импорта")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
