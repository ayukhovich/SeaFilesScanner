"""Однократный первоначальный импорт исходников в PDF и БД."""
import logging

from log_setup import setup_logging
from core.services.importer import run_test_conversion

logger = logging.getLogger(__name__)


def main() -> int:
    """Выполняет импорт один раз и возвращает код завершения."""
    setup_logging("initial")
    logger.info("Старт первоначального импорта")
    try:
        stats = run_test_conversion(source="initial")
    except Exception:
        logger.exception("Первоначальный импорт завершился ошибкой")
        return 1
    logger.info("Первоначальный импорт завершён: %s", stats)
    return 0 if stats.get("failed", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
