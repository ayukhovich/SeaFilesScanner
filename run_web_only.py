"""Запуск только Flet web UI; все данные берутся из REST core."""
import logging

from log_setup import setup_logging
from settings import settings

setup_logging("web")
logger = logging.getLogger(__name__)


def main() -> None:
    """Импортирует UI после настройки логов и запускает веб-сервер."""
    from web.app import run

    logger.info("Web UI (Flet): http://%s:%s", settings.api_host, settings.api_port)
    logger.info("REST core: %s", settings.rest_api_url)
    run()


if __name__ == "__main__":
    main()
