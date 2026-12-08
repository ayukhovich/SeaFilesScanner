"""SQLAlchemy engine/session и идемпотентные миграции схемы SQLite."""
import logging
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from core.models import Base
from settings import settings, resolve_local_path

logger = logging.getLogger(__name__)

_DB_SQL_LOG_MAX = 2000
# Worker обновляет heartbeat каждые ~30 секунд и при каждом обработанном
# файле. Если heartbeat нет дольше этого срока, запуск считается зависшим
# и больше не блокирует расписание и принудительное сканирование.
SCAN_HEARTBEAT_MINUTES = 10
# После рестарта REST даём воркеру короткую паузу: живой воркер успеет
# прислать heartbeat, а запуски от прошлой загрузки системы будут закрыты.
SCAN_RESTART_GRACE_MINUTES = 2


def _format_db_value(value) -> str:
    try:
        text = repr(value)
    except Exception:
        return "<unreprable>"
    if len(text) > _DB_SQL_LOG_MAX:
        return text[:_DB_SQL_LOG_MAX] + "…"
    return text


def _oneline_sql(statement) -> str:
    return " ".join(str(statement or "").split())

DB_PATH = Path(settings.db_path).resolve()
# check_same_thread=False нужен Flask/ботам с фоновыми потоками; WAL ниже
# позволяет читать БД, пока другой поток пишет.
engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False, "timeout": 30},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    """Включает внешние ключи, WAL и ожидание блокировки для каждого соединения."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.execute("PRAGMA busy_timeout = 30000")
    cursor.close()


@event.listens_for(engine, "before_cursor_execute")
def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    conn.info.setdefault("db_query_start", []).append(time.perf_counter())


@event.listens_for(engine, "after_cursor_execute")
def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    starts = conn.info.get("db_query_start") or []
    start = starts.pop() if starts else None
    duration_ms = (time.perf_counter() - start) * 1000 if start is not None else -1.0
    try:
        logger.info(
            "DB %.2f ms | sql=%s | params=%s",
            duration_ms,
            _oneline_sql(statement),
            _format_db_value(parameters),
        )
    except Exception:
        pass


@event.listens_for(engine, "handle_error")
def _handle_db_error(exception_context):
    conn = exception_context.connection
    starts = (conn.info.get("db_query_start") or []) if conn is not None else []
    start = starts.pop() if starts else None
    duration_ms = (time.perf_counter() - start) * 1000 if start is not None else -1.0
    try:
        logger.info(
            "DB ERROR %.2f ms | sql=%s | params=%s | error=%s",
            duration_ms,
            _oneline_sql(exception_context.statement),
            _format_db_value(exception_context.parameters),
            exception_context.original_exception,
        )
    except Exception:
        pass


@contextmanager
def get_session():
    """Открывает сессию: commit при успехе, rollback при исключении."""
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_file_created_at(path) -> str | None:
    """Возвращает дату создания файла с фолбэком под разные ОС."""
    if not path:
        return None
    try:
        st = resolve_local_path(path).stat()
    except (OSError, AttributeError):
        return None
    ts = getattr(st, "st_birthtime", None)
    if ts is None:
        ts = st.st_ctime if sys.platform == "win32" else st.st_mtime
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _ensure_column(conn, table: str, column: str, coltype: str) -> None:
    """Добавляет колонку, если её ещё нет в существующей таблице."""
    cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
    if not cols:
        return
    if column not in cols:
        try:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}"))
            logger.info("Migration: %s.%s added", table, column)
        except Exception as exc:
            logger.warning("Could not add %s.%s: %s", table, column, exc)


def _close_running_scan_runs(conn, cutoff_minutes: int, error: str) -> int:
    """Закрывает running-запуски без свежего heartbeat; возвращает их число."""
    result = conn.execute(
        text(
            """
            UPDATE scan_runs
            SET status = 'failed',
                finished_at = CURRENT_TIMESTAMP,
                error = :error
            WHERE status = 'running'
              AND COALESCE(heartbeat_at, started_at)
                  < datetime('now', :cutoff)
            """
        ),
        {
            "cutoff": f"-{cutoff_minutes} minutes",
            "error": error,
        },
    )
    return int(result.rowcount or 0)


def _expire_stale_scan_runs(conn) -> None:
    """Закрывает зависшие запуски, чтобы они не блокировали воркер."""
    closed = _close_running_scan_runs(
        conn,
        SCAN_HEARTBEAT_MINUTES,
        "Запуск автоматически закрыт: нет heartbeat дольше "
        f"{SCAN_HEARTBEAT_MINUTES} мин",
    )
    if closed:
        logger.warning("Expired %s stale scan runs", closed)


_stale_check_at = 0.0
_STALE_CHECK_INTERVAL_SEC = 60


def expire_stale_scan_runs(force: bool = False) -> int:
    """Периодически закрывает запуски без heartbeat (не чаще раза в минуту)."""
    global _stale_check_at
    now = time.monotonic()
    if not force and now - _stale_check_at < _STALE_CHECK_INTERVAL_SEC:
        return 0
    _stale_check_at = now
    try:
        with engine.begin() as conn:
            closed = _close_running_scan_runs(
                conn,
                SCAN_HEARTBEAT_MINUTES,
                "Запуск автоматически закрыт: нет heartbeat дольше "
                f"{SCAN_HEARTBEAT_MINUTES} мин",
            )
    except Exception as exc:
        logger.warning("Could not expire stale scan runs: %s", exc)
        return 0
    if closed:
        logger.warning("Expired %s stale scan runs", closed)
    return closed


def recover_interrupted_scan_runs(
    grace_minutes: int = SCAN_RESTART_GRACE_MINUTES,
) -> int:
    """Закрывает запуски, прерванные рестартом REST/системы.

    Вызывается один раз при старте REST: если процесс воркера пережил
    рестарт, он успеет прислать heartbeat и запуск останется активным.
    """
    with engine.begin() as conn:
        columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(scan_runs)"))
        }
        if not columns or "heartbeat_at" not in columns:
            return 0
        closed = _close_running_scan_runs(
            conn,
            grace_minutes,
            "Запуск прерван перезапуском системы: воркер перестал "
            "присылать heartbeat",
        )
    if closed:
        logger.warning("Recovered %s interrupted scan runs on startup", closed)
    return closed


def _backfill_scan_run_groups(conn) -> None:
    """Пересчитывает точные счётчики запусков по action из scan_files."""
    conn.execute(
        text(
            """
            UPDATE scan_runs
            SET added = COALESCE((
                    SELECT COUNT(*) FROM scan_files f
                    WHERE f.run_id = scan_runs.id AND f.action = 'add'
                ), 0),
                changed = COALESCE((
                    SELECT COUNT(*) FROM scan_files f
                    WHERE f.run_id = scan_runs.id AND f.action = 'edit'
                ), 0),
                converted = COALESCE((
                    SELECT COUNT(*) FROM scan_files f
                    WHERE f.run_id = scan_runs.id AND f.action = 'convert'
                ), 0)
            """
        )
    )


def _backfill_file_created_at(conn) -> None:
    """Заполняет file_created_at для старых записей, где колонка была NULL."""
    for table in ("processed_files", "source_files"):
        rows = conn.execute(
            text(
                f"SELECT id, local_path, created_at FROM {table} "
                "WHERE file_created_at IS NULL"
            )
        ).mappings().all()
        for row in rows:
            value = (
                get_file_created_at(row["local_path"])
                or row["created_at"]
                or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
            conn.execute(
                text(f"UPDATE {table} SET file_created_at = :v WHERE id = :id"),
                {"v": value, "id": row["id"]},
            )
        if rows:
            logger.info("Migration: %s.file_created_at backfilled (%s)", table, len(rows))


def _ensure_index(conn, name: str, table: str, columns: str) -> None:
    try:
        conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})"))
    except Exception as exc:
        logger.warning("Could not ensure index %s: %s", name, exc)


def _drop_index(conn, name: str) -> None:
    """Удаляет устаревший индекс; ошибка не должна ломать миграцию."""
    try:
        conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
    except Exception as exc:
        logger.warning("Could not drop index %s: %s", name, exc)


def _backfill_processed_source_links(conn) -> None:
    """Связывает processed_files с версиями исходников (source_file_id) по sha256/пути."""
    tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    if "processed_files" not in tables or "source_files" not in tables:
        return
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(processed_files)"))}
    if "source_file_id" not in cols:
        return
    try:
        res = conn.execute(text(
            """
            UPDATE processed_files
            SET source_file_id = (
                SELECT s.id FROM source_files s
                WHERE s.repo_id = processed_files.repo_id
                  AND s.path_in_seafile = processed_files.path_in_seafile
                  AND s.sha256 IS NOT NULL
                  AND s.sha256 = processed_files.sha256
                ORDER BY s.version_num DESC, s.id DESC
                LIMIT 1
            )
            WHERE source_file_id IS NULL
              AND sha256 IS NOT NULL
            """
        ))
        if res.rowcount:
            logger.info("Migration: processed_files.source_file_id linked by sha (%s)", res.rowcount)
    except Exception as exc:
        logger.warning("Could not backfill processed source links (sha): %s", exc)
    try:
        res = conn.execute(text(
            """
            UPDATE processed_files
            SET source_file_id = (
                SELECT s.id FROM source_files s
                WHERE s.repo_id = processed_files.repo_id
                  AND s.path_in_seafile = processed_files.path_in_seafile
                ORDER BY s.version_num DESC, s.id DESC
                LIMIT 1
            )
            WHERE source_file_id IS NULL
            """
        ))
        if res.rowcount:
            logger.info("Migration: processed_files.source_file_id linked by path (%s)", res.rowcount)
    except Exception as exc:
        logger.warning("Could not backfill processed source links (path): %s", exc)


def init_db() -> None:
    """Создаёт схему и выполняет идемпотентные миграции (без отдельного migration tool)."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)

    # create_all не добавляет недостающие колонки/индексы в существующие таблицы,
    # поэтому для старых БД делаем это явно.
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in {
            "processed_files": {
                "sha256": "TEXT",
                "crc32": "TEXT",
                "file_created_at": "TEXT",
                "source_file_id": "INTEGER",
            },
            "source_files": {
                "sha256": "TEXT",
                "crc32": "TEXT",
                "file_created_at": "TEXT",
            },
            "test_conversions": {"sha256": "TEXT", "crc32": "TEXT"},
            "scan_runs": {
                "converted": "INTEGER DEFAULT 0",
                "heartbeat_at": "TEXT",
            },
            "email_log": {
                "mail_type": "TEXT DEFAULT 'unscheduled'",
                "message_body": "TEXT",
            },
        }.items():
            if table in tables:
                for column, coltype in columns.items():
                    _ensure_column(conn, table, column, coltype)

        if "processed_files" in tables:
            _ensure_index(conn, "idx_processed_source_file", "processed_files", "source_file_id")
            _ensure_index(conn, "idx_processed_path", "processed_files", "path_in_seafile")
            _ensure_index(conn, "idx_processed_created", "processed_files", "created_at")
            _ensure_index(conn, "idx_processed_path_sha", "processed_files", "path_in_seafile, sha256")
            _ensure_index(conn, "idx_processed_repo_path", "processed_files", "repo_id, path_in_seafile")
        if "deleted_files" in tables:
            _ensure_index(conn, "idx_deleted_deleted_at", "deleted_files", "deleted_at")
        if "source_files" in tables:
            _ensure_index(conn, "idx_source_path", "source_files", "path_in_seafile")
            _ensure_index(conn, "idx_source_orig", "source_files", "original_name")
            _ensure_index(conn, "idx_source_created", "source_files", "created_at")
            _ensure_index(conn, "idx_source_path_sha", "source_files", "path_in_seafile, sha256")
        if "scan_runs" in tables:
            # date(started_at,'localtime') — недетерминированное выражение:
            # новые SQLite запрещают такой индекс и ломают INSERT. Хватает
            # обычного индекса по started_at, поэтому старый удаляем.
            _drop_index(conn, "idx_scan_runs_day_local")
            _ensure_index(conn, "idx_scan_runs_started", "scan_runs", "started_at")
            _expire_stale_scan_runs(conn)
            if "scan_files" in tables:
                _backfill_scan_run_groups(conn)
        if "scan_files" in tables:
            _ensure_index(conn, "idx_scan_files_run_action", "scan_files", "run_id, action")
        if "email_log" in tables:
            _ensure_index(conn, "idx_email_log_type", "email_log", "mail_type")

        if "processed_files" in tables and "source_files" in tables:
            _backfill_file_created_at(conn)
            _backfill_processed_source_links(conn)
    logger.info("Database initialized: %s", DB_PATH)
