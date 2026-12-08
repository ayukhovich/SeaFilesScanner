"""Периодический запуск удалённого сканирования по расписанию из REST."""
import logging
import time
from datetime import datetime

from clients.rest_client import RESTClient, RESTError
from log_setup import rotate_log, setup_logging
from scan.worker import run_scan

logger = logging.getLogger(__name__)

POLL_SECONDS = 30


def _parse(value: str | None) -> datetime | None:
    """Разбирает ISO-время ответа REST."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _sleep_seconds(seconds: float) -> int:
    """Ограничивает ожидание, чтобы изменения настроек подхватывались быстро."""
    return max(1, min(POLL_SECONDS, int(seconds)))


def main() -> None:
    """Бесконечный цикл scan worker с ротацией лога и динамическим расписанием."""
    setup_logging("scan-loop")
    client = RESTClient()
    next_run_at: datetime | None = None
    logger.info("Remote scan loop started; schedule is loaded from REST")

    while True:
        try:
            decision = client.scan_decision()
            server_now = _parse(decision.get("now"))
            proposed = _parse(decision.get("next_run_at"))
        except RESTError as exc:
            logger.error("Could not load scan schedule: %s", exc.message)
            time.sleep(POLL_SECONDS)
            continue

        if proposed and (next_run_at is None or proposed < next_run_at):
            next_run_at = proposed

        if decision.get("running"):
            logger.info("Scan is already running; skipping this poll")
            time.sleep(POLL_SECONDS)
            continue

        force = bool(decision.get("force"))
        scheduled_due = not (next_run_at and server_now and server_now < next_run_at)
        if not force and (not decision.get("allowed") or not scheduled_due):
            wait = (
                decision.get("wait_seconds", POLL_SECONDS)
                if not decision.get("allowed")
                else POLL_SECONDS
            )
            time.sleep(_sleep_seconds(wait))
            continue

        rotate_log("scan-loop")
        try:
            stats = run_scan(source="forced" if force else "scan-loop")
            logger.info("Remote scan finished: %s", stats)
        except Exception:
            logger.exception("Remote scan loop iteration failed")
        finally:
            if force:
                try:
                    client.clear_force_scan()
                except RESTError:
                    logger.exception("Could not clear forced scan request")

        try:
            decision = client.scan_decision()
        except RESTError as exc:
            logger.error("Could not refresh scan schedule: %s", exc.message)
            time.sleep(POLL_SECONDS)
            continue
        next_run_at = _parse(decision.get("next_run_at"))
        server_now = _parse(decision.get("now"))
        wait = (
            (next_run_at - server_now).total_seconds()
            if next_run_at and server_now
            else decision.get("wait_seconds", POLL_SECONDS)
        )
        time.sleep(_sleep_seconds(wait))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
