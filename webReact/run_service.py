"""Run webReact python service (BFF for React frontend)."""
import logging
import sys
from pathlib import Path

# Allow running as `python webReact/run_service.py` from repo root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from log_setup import setup_logging
from settings import settings

setup_logging("webreact")
logger = logging.getLogger(__name__)


def main() -> None:
    from webReact.service.app import create_app

    host = "0.0.0.0"
    port = 8090
    app = create_app()
    logger.info("webReact service listening on http://%s:%s", host, port)
    logger.info("REST core: %s", settings.rest_api_url)
    app.run(host=host, port=port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
