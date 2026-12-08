"""Запуск только Flask REST core."""
import logging

from log_setup import setup_logging
from rest.app import create_app
from settings import settings

setup_logging("rest")
logger = logging.getLogger(__name__)


def main() -> None:
    """Создаёт приложение и запускает встроенный сервер Flask."""
    app = create_app()
    logger.info(
        "REST core listening on http://%s:%s", settings.rest_api_host, settings.rest_api_port
    )
    app.run(
        host=settings.rest_api_host,
        port=settings.rest_api_port,
        threaded=True,
        use_reloader=False,
    )


if __name__ == "__main__":
    main()
