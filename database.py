"""
SQLite-слой приложения: схема, миграции, CRUD-хелперы.
Все обращения к БД — через get_db().
"""
import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from settings import settings, resolve_local_path

logger = logging.getLogger(__name__)


# ============================================================
# Подключение
# ============================================================
def get_db() -> sqlite3.Connection:
    """Открывает соединение с row_factory=Row. Коммит — через context manager."""
    conn = sqlite3.connect(settings.db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Включаем внешние ключи (на будущее) и WAL для конкурентного доступа
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def get_file_created_at(path) -> str | None:
    """Время создания файла по данным ОС.

    Порядок: st_birthtime → st_ctime (Windows) → st_mtime.
    Возвращает 'YYYY-MM-DD HH:MM:SS' или None, если файл недоступен.
    """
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


# ============================================================
# Инициализация схемы + миграции
# ============================================================
def init_db() -> None:
    with get_db() as conn:
        conn.executescript("""
        -- Пользователи Telegram (для рассылки отчётов)
        CREATE TABLE IF NOT EXISTS tg_users (
            chat_id INTEGER PRIMARY KEY,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- Добавленные/изменённые файлы (PDF)
        CREATE TABLE IF NOT EXISTS processed_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_name TEXT,
            original_name TEXT,
            path_in_seafile TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            file_created_at TEXT,
            local_path TEXT,
            repo_id TEXT,
            action TEXT,               -- 'add' | 'edit'
            notified INTEGER DEFAULT 0,
            sha256 TEXT,
            crc32 TEXT
        );

        -- Удалённые файлы
        CREATE TABLE IF NOT EXISTS deleted_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_name TEXT,
            path_in_seafile TEXT,
            deleted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            notified INTEGER DEFAULT 0
        );

        -- Исходники (Word/Excel) с версионированием
        CREATE TABLE IF NOT EXISTS source_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_name TEXT NOT NULL,
            file_ext TEXT,
            path_in_seafile TEXT,
            repo_id TEXT,
            commit_id TEXT,
            version_num INTEGER,
            local_path TEXT NOT NULL,
            file_size INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            file_created_at TEXT,
            sha256 TEXT,
            crc32 TEXT,
            UNIQUE(repo_id, path_in_seafile, commit_id)
        );

        -- Результаты тестовой конвертации
        CREATE TABLE IF NOT EXISTS test_conversions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL,
            source_name TEXT NOT NULL,
            source_ext TEXT,
            source_size INTEGER,
            pdf_path TEXT,
            pdf_size INTEGER,
            status TEXT,               -- 'success' | 'failed' | 'skipped' | 'copied'
            error TEXT,
            duration_ms INTEGER,
            sha256 TEXT,
            crc32 TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- История запусков сканирования/импорта
        CREATE TABLE IF NOT EXISTS scan_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP,
            status TEXT DEFAULT 'running',  -- running | success | partial | empty | failed
            source TEXT,                    -- initial | incremental | manual
            total INTEGER DEFAULT 0,
            success INTEGER DEFAULT 0,
            failed INTEGER DEFAULT 0,
            skipped INTEGER DEFAULT 0,
            copied INTEGER DEFAULT 0,
            added INTEGER DEFAULT 0,
            changed INTEGER DEFAULT 0,
            error TEXT
        );

        -- Файлы, обработанные в рамках запуска сканирования
        CREATE TABLE IF NOT EXISTS scan_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            original_name TEXT,
            path_in_seafile TEXT,
            action TEXT,               -- add | edit | convert | skip | failed
            status TEXT,               -- success | copied | skipped | failed
            pdf_name TEXT,
            error TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(run_id) REFERENCES scan_runs(id) ON DELETE CASCADE
        );

        -- Индексы для частых запросов
        CREATE INDEX IF NOT EXISTS idx_processed_notified
            ON processed_files(notified);
        CREATE INDEX IF NOT EXISTS idx_deleted_notified
            ON deleted_files(notified);
        CREATE INDEX IF NOT EXISTS idx_source_repo_path
            ON source_files(repo_id, path_in_seafile);
        CREATE INDEX IF NOT EXISTS idx_source_sha
            ON source_files(sha256);
        CREATE INDEX IF NOT EXISTS idx_processed_orig
            ON processed_files(original_name);
        CREATE INDEX IF NOT EXISTS idx_scan_runs_started
            ON scan_runs(started_at);
        CREATE INDEX IF NOT EXISTS idx_scan_files_run
            ON scan_files(run_id);
        CREATE INDEX IF NOT EXISTS idx_scan_files_created
            ON scan_files(created_at);
        """)

        # ----- Миграции для существующих БД -----
        _ensure_column(conn, "processed_files", "sha256", "TEXT")
        _ensure_column(conn, "processed_files", "crc32", "TEXT")
        _ensure_column(conn, "processed_files", "file_created_at", "TEXT")
        _ensure_column(conn, "source_files", "sha256", "TEXT")
        _ensure_column(conn, "source_files", "crc32", "TEXT")
        _ensure_column(conn, "source_files", "file_created_at", "TEXT")
        _ensure_column(conn, "test_conversions", "sha256", "TEXT")
        _ensure_column(conn, "test_conversions", "crc32", "TEXT")

        _backfill_file_created_at(conn)

    logger.info(f"БД инициализирована: {settings.db_path}")


def _ensure_column(conn: sqlite3.Connection, table: str,
                   column: str, coltype: str) -> None:
    """Добавляет колонку, если её ещё нет (SQLite не поддерживает IF NOT EXISTS в ALTER)."""
    try:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.OperationalError:
        return
    if column not in cols:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")
            logger.info(f"Миграция: {table}.{column} добавлена")
        except sqlite3.OperationalError as e:
            logger.warning(f"Не удалось добавить {table}.{column}: {e}")


def _backfill_file_created_at(conn: sqlite3.Connection) -> None:
    """Заполняет file_created_at у старых записей: ОС → created_at."""
    for table in ("processed_files", "source_files"):
        rows = conn.execute(
            f"SELECT id, local_path, created_at FROM {table} "
            f"WHERE file_created_at IS NULL"
        ).fetchall()
        for row in rows:
            value = (get_file_created_at(row["local_path"])
                     or row["created_at"]
                     or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            conn.execute(
                f"UPDATE {table} SET file_created_at = ? WHERE id = ?",
                (value, row["id"]),
            )
        if rows:
            logger.info(f"Миграция: {table}.file_created_at заполнено ({len(rows)})")


# ============================================================
# tg_users
# ============================================================
def add_tg_user(chat_id: int) -> None:
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO tg_users (chat_id) VALUES (?)", (chat_id,))


def get_all_tg_users() -> list[int]:
    with get_db() as conn:
        return [r["chat_id"] for r in conn.execute("SELECT chat_id FROM tg_users")]


# ============================================================
# processed_files
# ============================================================
def add_processed_file(file_name: str, original_name: str, path_in_seafile: str,
                       local_path, repo_id: str, action: str,
                       sha256: str | None = None,
                       crc32: str | None = None,
                       file_created_at: str | None = None) -> int:
    """Возвращает id вставленной записи."""
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO processed_files
            (file_name, original_name, path_in_seafile, local_path,
             repo_id, action, sha256, crc32, file_created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
        """, (file_name, original_name, path_in_seafile, str(local_path),
              repo_id, action, sha256, crc32, file_created_at))
        return cur.lastrowid


def get_unnotified_processed():
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM processed_files WHERE notified = 0 ORDER BY id"
        ).fetchall()


def get_processed_by_id(file_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM processed_files WHERE id = ?", (file_id,)
        ).fetchone()


def get_last_processed_hash(original_name: str) -> str | None:
    """SHA-256 последней записи по original_name (для сравнения при изменении)."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT sha256 FROM processed_files
            WHERE original_name = ?
            ORDER BY id DESC LIMIT 1
        """, (original_name,)).fetchone()
        return row["sha256"] if row and row["sha256"] else None


# ============================================================
# deleted_files
# ============================================================
def add_deleted_file(original_name: str, path_in_seafile: str) -> int:
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO deleted_files (original_name, path_in_seafile)
            VALUES (?, ?)
        """, (original_name, path_in_seafile))
        return cur.lastrowid


def get_unnotified_deleted():
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM deleted_files WHERE notified = 0 ORDER BY id"
        ).fetchall()


# ============================================================
# source_files
# ============================================================
def add_source_file(original_name: str, file_ext: str, path_in_seafile: str,
                    repo_id: str, commit_id: str, version_num: int,
                    local_path, file_size: int,
                    sha256: str | None = None,
                    crc32: str | None = None,
                    file_created_at: str | None = None) -> None:
    with get_db() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO source_files
            (original_name, file_ext, path_in_seafile, repo_id,
             commit_id, version_num, local_path, file_size,
             sha256, crc32, file_created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
        """, (original_name, file_ext, path_in_seafile, repo_id,
              commit_id or "", version_num, str(local_path), file_size,
              sha256, crc32, file_created_at))


def next_version_num(repo_id: str, path: str) -> int:
    """Следующий номер версии для (repo_id, path_in_seafile)."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT MAX(version_num) AS v FROM source_files
            WHERE repo_id = ? AND path_in_seafile = ?
        """, (repo_id, path)).fetchone()
        return (row["v"] or 0) + 1


def get_source_by_id(source_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM source_files WHERE id = ?", (source_id,)
        ).fetchone()


def get_source_by_commit(repo_id: str, path: str, commit_id: str):
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM source_files
            WHERE repo_id = ? AND path_in_seafile = ? AND commit_id = ?
        """, (repo_id, path, commit_id)).fetchone()


def get_sources_for_processed(processed_id: int) -> list:
    """Все исходники (все версии) для файла из processed_files."""
    with get_db() as conn:
        p = conn.execute(
            "SELECT repo_id, path_in_seafile FROM processed_files WHERE id = ?",
            (processed_id,),
        ).fetchone()
        if not p:
            return []
        return conn.execute("""
            SELECT * FROM source_files
            WHERE repo_id = ? AND path_in_seafile = ?
            ORDER BY version_num DESC
        """, (p["repo_id"], p["path_in_seafile"])).fetchall()


def get_last_source_hash(original_name: str) -> str | None:
    """SHA-256 последней версии исходника по original_name."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT sha256 FROM source_files
            WHERE original_name = ?
            ORDER BY id DESC LIMIT 1
        """, (original_name,)).fetchone()
        return row["sha256"] if row and row["sha256"] else None


def get_all_source_files_for_period(start: str, end: str) -> list:
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM source_files
            WHERE created_at >= ? AND created_at < ?
            ORDER BY created_at DESC
        """, (start, end)).fetchall()


# ============================================================
# Уведомления (notified)
# ============================================================
def mark_notified(table: str, ids: list[int]) -> None:
    """Помечает записи как отправленные. table: 'processed_files' | 'deleted_files'."""
    if not ids:
        return
    if table not in ("processed_files", "deleted_files"):
        raise ValueError(f"Недопустимая таблица: {table}")
    ph = ",".join("?" * len(ids))
    with get_db() as conn:
        conn.execute(f"UPDATE {table} SET notified = 1 WHERE id IN ({ph})", ids)


# ============================================================
# test_conversions
# ============================================================
def add_test_conversion(source_path: str, source_name: str, source_ext: str,
                        source_size: int, pdf_path: str | None, pdf_size: int,
                        status: str, error: str | None, duration_ms: int,
                        sha256: str | None = None,
                        crc32: str | None = None) -> int:
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO test_conversions
            (source_path, source_name, source_ext, source_size,
             pdf_path, pdf_size, status, error, duration_ms, sha256, crc32)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (source_path, source_name, source_ext, source_size,
              pdf_path, pdf_size, status, error, duration_ms, sha256, crc32))
        return cur.lastrowid


def get_test_stats(limit: int = 50) -> list:
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM test_conversions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


# ============================================================
# scan_runs / scan_files
# ============================================================
def start_scan_run(source: str = "manual") -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO scan_runs (source, status) VALUES (?, 'running')",
            (source,),
        )
        return cur.lastrowid


def add_scan_file(run_id: int, original_name: str, path_in_seafile: str,
                  action: str, status: str, pdf_name: str | None = None,
                  error: str | None = None) -> int:
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO scan_files
            (run_id, original_name, path_in_seafile, action, status, pdf_name, error)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (run_id, original_name, path_in_seafile, action, status,
              pdf_name, error))
        return cur.lastrowid


def finish_scan_run(run_id: int, stats: dict,
                    status: str | None = None,
                    error: str | None = None) -> None:
    total = int(stats.get("total", 0) or 0)
    failed = int(stats.get("failed", 0) or 0)
    if status is None:
        if total == 0:
            status = "empty"
        elif failed:
            status = "partial"
        else:
            status = "success"
    with get_db() as conn:
        row = conn.execute("""
            SELECT
                SUM(CASE WHEN status IN ('success', 'copied') THEN 1 ELSE 0 END) AS added,
                SUM(CASE WHEN action = 'edit' THEN 1 ELSE 0 END) AS changed
            FROM scan_files WHERE run_id = ?
        """, (run_id,)).fetchone()
        added = int(row["added"] or 0)
        changed = int(row["changed"] or 0)
        conn.execute("""
            UPDATE scan_runs
            SET finished_at = CURRENT_TIMESTAMP, status = ?,
                total = ?, success = ?, failed = ?, skipped = ?, copied = ?,
                added = ?, changed = ?, error = ?
            WHERE id = ?
        """, (
            status, total,
            int(stats.get("success", 0) or 0),
            failed,
            int(stats.get("skipped", 0) or 0),
            int(stats.get("copied", 0) or 0),
            added, changed, error, run_id,
        ))


def get_scan_days(limit: int = 30, offset: int = 0) -> list:
    with get_db() as conn:
        return conn.execute("""
            SELECT
                date(started_at, 'localtime') AS day,
                MIN(started_at) AS first_at,
                MAX(started_at) AS last_at,
                COUNT(*) AS runs,
                COALESCE(SUM(total), 0) AS total,
                COALESCE(SUM(added), 0) AS added,
                COALESCE(SUM(changed), 0) AS changed,
                COALESCE(SUM(success), 0) AS success,
                COALESCE(SUM(copied), 0) AS copied,
                COALESCE(SUM(skipped), 0) AS skipped,
                COALESCE(SUM(failed), 0) AS failed
            FROM scan_runs
            GROUP BY date(started_at, 'localtime')
            ORDER BY day DESC
            LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()


def count_scan_days() -> int:
    with get_db() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT date(started_at, 'localtime')) FROM scan_runs"
        ).fetchone()[0]


def get_scan_day_summary(day: str):
    with get_db() as conn:
        return conn.execute("""
            SELECT
                date(started_at, 'localtime') AS day,
                MIN(started_at) AS first_at,
                MAX(started_at) AS last_at,
                COUNT(*) AS runs,
                COALESCE(SUM(total), 0) AS total,
                COALESCE(SUM(added), 0) AS added,
                COALESCE(SUM(changed), 0) AS changed,
                COALESCE(SUM(success), 0) AS success,
                COALESCE(SUM(copied), 0) AS copied,
                COALESCE(SUM(skipped), 0) AS skipped,
                COALESCE(SUM(failed), 0) AS failed
            FROM scan_runs
            WHERE date(started_at, 'localtime') = ?
            GROUP BY date(started_at, 'localtime')
        """, (day,)).fetchone()


def get_scan_runs_for_day(day: str, limit: int = 50, offset: int = 0) -> list:
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM scan_runs
            WHERE date(started_at, 'localtime') = ?
            ORDER BY started_at DESC, id DESC
            LIMIT ? OFFSET ?
        """, (day, limit, offset)).fetchall()


def count_scan_runs_for_day(day: str) -> int:
    with get_db() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM scan_runs WHERE date(started_at, 'localtime') = ?",
            (day,),
        ).fetchone()[0]


def get_scan_files_for_day(day: str, limit: int = 50, offset: int = 0,
                           status: str | None = None) -> list:
    params: list = [day]
    status_sql = ""
    if status == "added":
        status_sql = " AND f.status IN ('success', 'copied')"
    elif status:
        status_sql = " AND f.status = ?"
        params.append(status)
    params.extend([limit, offset])
    with get_db() as conn:
        return conn.execute(f"""
            SELECT f.*, r.started_at, r.source
            FROM scan_files f
            JOIN scan_runs r ON r.id = f.run_id
            WHERE date(r.started_at, 'localtime') = ?{status_sql}
            ORDER BY r.started_at DESC, f.id DESC
            LIMIT ? OFFSET ?
        """, params).fetchall()


def count_scan_files_for_day(day: str, status: str | None = None) -> int:
    params: list = [day]
    status_sql = ""
    if status == "added":
        status_sql = " AND f.status IN ('success', 'copied')"
    elif status:
        status_sql = " AND f.status = ?"
        params.append(status)
    with get_db() as conn:
        return conn.execute(f"""
            SELECT COUNT(*) FROM scan_files f
            JOIN scan_runs r ON r.id = f.run_id
            WHERE date(r.started_at, 'localtime') = ?{status_sql}
        """, params).fetchone()[0]


def get_scan_run_by_id(run_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM scan_runs WHERE id = ?", (run_id,)
        ).fetchone()


def get_scan_files_for_run(run_id: int, limit: int = 100,
                           offset: int = 0) -> list:
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM scan_files
            WHERE run_id = ?
            ORDER BY id
            LIMIT ? OFFSET ?
        """, (run_id, limit, offset)).fetchall()


def count_scan_files_for_run(run_id: int) -> int:
    with get_db() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM scan_files WHERE run_id = ?", (run_id,)
        ).fetchone()[0]


def get_scan_file_by_id(file_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM scan_files WHERE id = ?", (file_id,)
        ).fetchone()


def get_source_versions_for_path(path_in_seafile: str) -> list:
    if not path_in_seafile:
        return []
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num DESC, id DESC
        """, (path_in_seafile,)).fetchall()


def find_processed_pdf(path_in_seafile: str, file_name: str | None = None,
                       sha256: str | None = None):
    if not path_in_seafile:
        return None
    sql = "SELECT * FROM processed_files WHERE path_in_seafile = ?"
    params: list = [path_in_seafile]
    if file_name:
        sql += " AND file_name = ?"
        params.append(file_name)
    if sha256:
        sql += " AND sha256 = ?"
        params.append(sha256)
    sql += " ORDER BY id DESC LIMIT 1"
    with get_db() as conn:
        return conn.execute(sql, params).fetchone()


def get_source_files_page(limit: int = 100, offset: int = 0,
                          sort: str = "updated_desc") -> list:
    direction = "ASC" if sort == "updated_asc" else "DESC"
    with get_db() as conn:
        return conn.execute(f"""
            WITH ranked AS (
                SELECT s.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY s.path_in_seafile
                           ORDER BY s.version_num DESC, s.id DESC
                       ) AS rn,
                       COUNT(*) OVER (
                           PARTITION BY s.path_in_seafile
                       ) AS version_count
                FROM source_files s
            )
            SELECT * FROM ranked
            WHERE rn = 1
            ORDER BY created_at {direction}, id {direction}
            LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()


def count_source_files() -> int:
    with get_db() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT path_in_seafile) FROM source_files"
        ).fetchone()[0]


def get_processed_pdfs_for_paths(paths: list[str]) -> list:
    paths = [p for p in paths if p]
    if not paths:
        return []
    placeholders = ",".join("?" for _ in paths)
    with get_db() as conn:
        return conn.execute(f"""
            SELECT * FROM processed_files
            WHERE path_in_seafile IN ({placeholders})
            ORDER BY id DESC
        """, paths).fetchall()


def clear_test_conversions() -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM test_conversions")