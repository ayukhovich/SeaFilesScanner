"""Слой доступа к данным на SQLAlchemy-сессиях.

Запросы сохраняют поведение и схему старой SQLite, чтобы существующий bot.db
продолжал работать. Публичные функции возвращают dict/list, готовые к JSON/REST.
"""
import json
from collections import defaultdict

from sqlalchemy import text

from core.db import SCAN_HEARTBEAT_MINUTES, get_session
from core.services.storage import folder_of, in_folder


def _rows(result) -> list[dict]:
    """Преобразует результат SQLAlchemy в список обычных словарей."""
    return [dict(row) for row in result.mappings().all()]


def _row(result) -> dict | None:
    """Возвращает первую строку как dict или None."""
    row = result.mappings().first()
    return dict(row) if row else None


# ============================================================
# app_settings
# ============================================================
def get_app_settings() -> dict[str, str]:
    """Возвращает все сохранённые рабочие настройки как key -> value."""
    with get_session() as session:
        rows = session.execute(
            text("SELECT key, value FROM app_settings")
        ).mappings().all()
    return {row["key"]: row["value"] for row in rows if row["value"] is not None}


def get_app_setting(key: str) -> str | None:
    """Возвращает одно сохранённое значение или None."""
    with get_session() as session:
        row = session.execute(
            text("SELECT value FROM app_settings WHERE key = :key"),
            {"key": key},
        ).mappings().first()
    return row["value"] if row else None


def set_app_settings(values: dict[str, str]) -> None:
    """Идемпотентно сохраняет рабочие настройки."""
    if not values:
        return
    statement = text(
        "INSERT INTO app_settings (key, value, updated_at) "
        "VALUES (:key, :value, CURRENT_TIMESTAMP) "
        "ON CONFLICT(key) DO UPDATE SET "
        "value = excluded.value, updated_at = CURRENT_TIMESTAMP"
    )
    with get_session() as session:
        for key, value in values.items():
            session.execute(statement, {"key": key, "value": str(value)})


def set_app_setting(key: str, value: str) -> None:
    """Сохраняет одно значение рабочей настройки."""
    set_app_settings({key: value})


# ============================================================
# Telegram users
# ============================================================
def add_tg_user(chat_id: int) -> None:
    """Идемпотентно добавляет подписчика Telegram-отчётов."""
    with get_session() as session:
        session.execute(
            text("INSERT OR IGNORE INTO tg_users (chat_id) VALUES (:chat_id)"),
            {"chat_id": chat_id},
        )


def get_all_tg_users() -> list[int]:
    """Возвращает chat_id всех подписчиков отчётов."""
    with get_session() as session:
        result = session.execute(text("SELECT chat_id FROM tg_users"))
        return [row[0] for row in result]


def list_tg_users() -> list[dict]:
    """Возвращает подписчиков отчётов с датой добавления."""
    with get_session() as session:
        return _rows(session.execute(
            text(
                "SELECT chat_id, added_at FROM tg_users "
                "ORDER BY added_at DESC, chat_id DESC"
            )
        ))


# ============================================================
# Telegram bot log
# ============================================================
def add_bot_log(
    action: str,
    status: str = "ok",
    chat_id: int | None = None,
    details: str | None = None,
    error: str | None = None,
) -> int:
    """Добавляет запись о действии Telegram-бота."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO bot_log (action, status, chat_id, details, error)
                VALUES (:action, :status, :chat_id, :details, :error)
                """
            ),
            {
                "action": action,
                "status": status,
                "chat_id": chat_id,
                "details": details,
                "error": error,
            },
        )
        return int(result.lastrowid or 0)


def _bot_log_where(
    status: str | None = None,
    action: str | None = None,
    chat_id: int | None = None,
) -> tuple[str, dict]:
    """Собирает WHERE и параметры для журнала бота."""
    clauses: list[str] = []
    params: dict = {}
    if status:
        clauses.append("status = :status")
        params["status"] = status
    if action:
        clauses.append("action = :action")
        params["action"] = action
    if chat_id is not None:
        clauses.append("chat_id = :chat_id")
        params["chat_id"] = chat_id
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def count_bot_logs(
    status: str | None = None,
    action: str | None = None,
    chat_id: int | None = None,
) -> int:
    """Считает записи журнала бота с учётом фильтров."""
    where, params = _bot_log_where(status, action, chat_id)
    with get_session() as session:
        return int(session.execute(
            text(f"SELECT COUNT(*) FROM bot_log{where}"), params
        ).scalar_one())


def list_bot_logs(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    action: str | None = None,
    chat_id: int | None = None,
) -> list[dict]:
    """Возвращает последние действия бота с пагинацией."""
    where, params = _bot_log_where(status, action, chat_id)
    params["limit"] = max(1, min(int(limit), 500))
    params["offset"] = max(0, int(offset))
    with get_session() as session:
        return _rows(session.execute(
            text(
                f"SELECT * FROM bot_log{where} "
                "ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        ))


# ============================================================
# processed_files
# ============================================================
def add_processed_file(
    file_name: str,
    original_name: str,
    path_in_seafile: str,
    local_path,
    repo_id: str,
    action: str,
    sha256: str | None = None,
    crc32: str | None = None,
    file_created_at: str | None = None,
    source_file_id: int | None = None,
) -> int:
    """Insert processed PDF/file and return id."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO processed_files
                (file_name, original_name, path_in_seafile, local_path,
                 repo_id, action, sha256, crc32, file_created_at, source_file_id)
                VALUES (:file_name, :original_name, :path_in_seafile, :local_path,
                        :repo_id, :action, :sha256, :crc32,
                        COALESCE(:file_created_at, CURRENT_TIMESTAMP), :source_file_id)
                """
            ),
            {
                "file_name": file_name,
                "original_name": original_name,
                "path_in_seafile": path_in_seafile,
                "local_path": str(local_path),
                "repo_id": repo_id,
                "action": action,
                "sha256": sha256,
                "crc32": crc32,
                "file_created_at": file_created_at,
                "source_file_id": source_file_id,
            },
        )
        return int(result.lastrowid or 0)

def get_unnotified_processed() -> list[dict]:
    """Обработанные файлы, ещё не попавшие в отчёт."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM processed_files "
                    "WHERE notified = 0 ORDER BY id"
                )
            )
        )


def get_processed_by_id(file_id: int) -> dict | None:
    """Ищет обработанный файл по id."""
    with get_session() as session:
        return _row(
            session.execute(
                text("SELECT * FROM processed_files WHERE id = :id"),
                {"id": file_id},
            )
        )


def get_last_processed_hash(original_name: str) -> str | None:
    """SHA-256 последней обработки файла с таким именем."""
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    "SELECT sha256 FROM processed_files "
                    "WHERE original_name = :name ORDER BY id DESC LIMIT 1"
                ),
                {"name": original_name},
            )
        )
        return row["sha256"] if row and row["sha256"] else None


def get_last_processed_hash_for_path(
    original_name: str, path_in_seafile: str
) -> str | None:
    """SHA-256 последней обработки файла по имени и полному пути."""
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    "SELECT sha256 FROM processed_files "
                    "WHERE original_name = :name AND path_in_seafile = :path "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"name": original_name, "path": path_in_seafile},
            )
        )
        return row["sha256"] if row and row["sha256"] else None


def get_processed_for_period(start: str, end: str) -> list[dict]:
    """Обработанные файлы за полуинтервал [start, end)."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM processed_files "
                    "WHERE created_at >= :start AND created_at < :end "
                    "ORDER BY created_at DESC"
                ),
                {"start": start, "end": end},
            )
        )


def get_deleted_for_period(start: str, end: str) -> list[dict]:
    """Удалённые файлы за полуинтервал [start, end)."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM deleted_files "
                    "WHERE deleted_at >= :start AND deleted_at < :end "
                    "ORDER BY deleted_at DESC"
                ),
                {"start": start, "end": end},
            )
        )


def get_processed_pdfs_for_paths(paths: list[str]) -> list[dict]:
    """Возвращает записи для набора путей; параметры строятся динамически."""
    paths = [p for p in paths if p]
    if not paths:
        return []
    # Имена параметров p0/p1/... не дают SQL-инъекции через значения путей.
    params = {f"p{i}": value for i, value in enumerate(paths)}
    placeholders = ",".join(f":p{i}" for i in range(len(paths)))
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    f"SELECT * FROM processed_files "
                    f"WHERE path_in_seafile IN ({placeholders}) "
                    "ORDER BY id DESC"
                ),
                params,
            )
        )


def find_processed_pdf(
    path_in_seafile: str | None,
    file_name: str | None = None,
    sha256: str | None = None,
) -> dict | None:
    """Ищет последнюю запись по пути с необязательными фильтрами."""
    if not path_in_seafile:
        return None
    sql = "SELECT * FROM processed_files WHERE path_in_seafile = :path"
    params = {"path": path_in_seafile}
    if file_name:
        sql += " AND file_name = :file_name"
        params["file_name"] = file_name
    if sha256:
        sql += " AND sha256 = :sha256"
        params["sha256"] = sha256
    sql += " ORDER BY id DESC LIMIT 1"
    with get_session() as session:
        return _row(session.execute(text(sql), params))


def find_processed_by_name(original_name: str) -> dict | None:
    """Последняя обработка файла по исходному имени."""
    with get_session() as session:
        return _row(
            session.execute(
                text(
                    "SELECT * FROM processed_files "
                    "WHERE original_name = :name ORDER BY id DESC LIMIT 1"
                ),
                {"name": original_name},
            )
        )


def get_processed_pdf_for_source(source_row: dict) -> dict | None:
    """PDF for a source version: prefer explicit link, then sha/path, then path/name."""
    sid = source_row.get("id")
    path = source_row.get("path_in_seafile")
    sha = source_row.get("sha256")
    with get_session() as session:
        if sid is not None:
            row = _row(session.execute(
                text("SELECT * FROM processed_files WHERE source_file_id = :sid ORDER BY id DESC LIMIT 1"),
                {"sid": sid},
            ))
            if row:
                return row
        if path and sha:
            row = _row(session.execute(
                text(
                    "SELECT * FROM processed_files "
                    "WHERE path_in_seafile = :path AND sha256 = :sha "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"path": path, "sha": sha},
            ))
            if row:
                return row
        if path:
            row = _row(session.execute(
                text("SELECT * FROM processed_files WHERE path_in_seafile = :path ORDER BY id DESC LIMIT 1"),
                {"path": path},
            ))
            if row:
                return row
        return _row(session.execute(
            text("SELECT * FROM processed_files WHERE original_name = :name ORDER BY id DESC LIMIT 1"),
            {"name": source_row.get("original_name")},
        ))

# ============================================================
# deleted_files
# ============================================================
def add_deleted_file(original_name: str, path_in_seafile: str) -> int:
    """Фиксирует удаление файла и возвращает id записи."""
    with get_session() as session:
        result = session.execute(
            text(
                "INSERT INTO deleted_files (original_name, path_in_seafile) "
                "VALUES (:name, :path)"
            ),
            {"name": original_name, "path": path_in_seafile},
        )
        return int(result.lastrowid or 0)


def get_unnotified_deleted() -> list[dict]:
    """Удаления, ещё не отправленные в отчёте."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM deleted_files "
                    "WHERE notified = 0 ORDER BY id"
                )
            )
        )


# ============================================================
# source_files
# ============================================================
def add_source_file(
    original_name: str,
    file_ext: str,
    path_in_seafile: str,
    repo_id: str,
    commit_id: str,
    version_num: int,
    local_path,
    file_size: int,
    sha256: str | None = None,
    crc32: str | None = None,
    file_created_at: str | None = None,
) -> int | None:
    """Insert source version and return its id."""
    with get_session() as session:
        session.execute(
            text(
                """
                INSERT OR IGNORE INTO source_files
                (original_name, file_ext, path_in_seafile, repo_id,
                 commit_id, version_num, local_path, file_size,
                 sha256, crc32, file_created_at)
                VALUES (:original_name, :file_ext, :path_in_seafile, :repo_id,
                        :commit_id, :version_num, :local_path, :file_size,
                        :sha256, :crc32,
                        COALESCE(:file_created_at, CURRENT_TIMESTAMP))
                """
            ),
            {
                "original_name": original_name,
                "file_ext": file_ext,
                "path_in_seafile": path_in_seafile,
                "repo_id": repo_id,
                "commit_id": commit_id or "",
                "version_num": version_num,
                "local_path": str(local_path),
                "file_size": file_size,
                "sha256": sha256,
                "crc32": crc32,
                "file_created_at": file_created_at,
            },
        )
        row = _row(
            session.execute(
                text(
                    "SELECT id FROM source_files WHERE repo_id = :repo "
                    "AND path_in_seafile = :path AND commit_id = :commit"
                ),
                {"repo": repo_id, "path": path_in_seafile, "commit": commit_id or ""},
            )
        )
        return int(row["id"]) if row else None

def next_version_num(repo_id: str, path: str) -> int:
    """Возвращает следующий номер версии для файла в репозитории."""
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    "SELECT MAX(version_num) AS v FROM source_files "
                    "WHERE repo_id = :repo AND path_in_seafile = :path"
                ),
                {"repo": repo_id, "path": path},
            )
        )
        return int((row or {}).get("v") or 0) + 1


def get_source_by_id(source_id: int) -> dict | None:
    """Находит версию исходника по id."""
    with get_session() as session:
        return _row(
            session.execute(
                text("SELECT * FROM source_files WHERE id = :id"),
                {"id": source_id},
            )
        )


def get_source_by_commit(repo_id: str, path: str, commit_id: str) -> dict | None:
    """Проверяет, не сохранён ли уже коммит этого файла."""
    with get_session() as session:
        return _row(
            session.execute(
                text(
                    "SELECT * FROM source_files WHERE repo_id = :repo "
                    "AND path_in_seafile = :path AND commit_id = :commit"
                ),
                {"repo": repo_id, "path": path, "commit": commit_id},
            )
        )


def get_sources_for_processed(processed_id: int) -> list[dict]:
    """Все версии исходника, связанные с обработанным файлом."""
    with get_session() as session:
        processed = _row(
            session.execute(
                text(
                    "SELECT repo_id, path_in_seafile FROM processed_files "
                    "WHERE id = :id"
                ),
                {"id": processed_id},
            )
        )
        if not processed:
            return []
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM source_files "
                    "WHERE repo_id = :repo AND path_in_seafile = :path "
                    "ORDER BY version_num DESC"
                ),
                {"repo": processed["repo_id"], "path": processed["path_in_seafile"]},
            )
        )


def get_last_source_hash(original_name: str) -> str | None:
    """SHA-256 последней версии исходника по имени."""
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    "SELECT sha256 FROM source_files "
                    "WHERE original_name = :name ORDER BY id DESC LIMIT 1"
                ),
                {"name": original_name},
            )
        )
        return row["sha256"] if row and row["sha256"] else None


def get_all_source_files_for_period(start: str, end: str) -> list[dict]:
    """Версии исходников, созданные в интервале [start, end)."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM source_files "
                    "WHERE created_at >= :start AND created_at < :end "
                    "ORDER BY created_at DESC"
                ),
                {"start": start, "end": end},
            )
        )


def get_source_versions_for_path(path_in_seafile: str | None) -> list[dict]:
    """Все версии файла по пути, новые сверху."""
    if not path_in_seafile:
        return []
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM source_files WHERE path_in_seafile = :path "
                    "ORDER BY version_num DESC, id DESC"
                ),
                {"path": path_in_seafile},
            )
        )


def get_latest_source_for_processed(processed_row: dict) -> dict | None:
    """Последняя версия исходника: сначала по пути, затем по имени."""
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    "SELECT * FROM source_files WHERE path_in_seafile = :path "
                    "ORDER BY version_num DESC LIMIT 1"
                ),
                {"path": processed_row.get("path_in_seafile")},
            )
        )
        if row:
            return row
        return _row(
            session.execute(
                text(
                    "SELECT * FROM source_files WHERE original_name = :name "
                    "ORDER BY version_num DESC LIMIT 1"
                ),
                {"name": processed_row.get("original_name")},
            )
        )


def count_source_files() -> int:
    """Число уникальных файлов (путей) среди исходников."""
    with get_session() as session:
        result = session.execute(
            text("SELECT COUNT(DISTINCT path_in_seafile) FROM source_files")
        )
        return int(result.scalar() or 0)


def get_source_files_page(
    limit: int = 100, offset: int = 0, sort: str = "updated_desc"
) -> list[dict]:
    """Страница последних версий, по одной строке на path_in_seafile."""
    direction = "ASC" if sort == "updated_asc" else "DESC"
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    f"""
                    -- ROW_NUMBER выбирает последнюю версию каждого файла,
                    -- COUNT сохраняет общее число версий для UI.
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
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {"limit": limit, "offset": offset},
            )
        )




# ============================================================
# PDF diffs
# ============================================================
def find_source_version_for_processed(original_name: str, path_in_seafile: str, sha256: str | None = None):
    """Find best-matching source version for a processed file context."""
    with get_session() as session:
        if sha256:
            row = _row(session.execute(
                text(
                    "SELECT * FROM source_files WHERE path_in_seafile = :path "
                    "AND sha256 = :sha ORDER BY version_num DESC, id DESC LIMIT 1"
                ),
                {"path": path_in_seafile, "sha": sha256},
            ))
            if row:
                return row
        row = _row(session.execute(
            text(
                "SELECT * FROM source_files WHERE path_in_seafile = :path "
                "ORDER BY version_num DESC, id DESC LIMIT 1"
            ),
            {"path": path_in_seafile},
        ))
        if row:
            return row
        return _row(session.execute(
            text(
                "SELECT * FROM source_files WHERE original_name = :name "
                "ORDER BY version_num DESC, id DESC LIMIT 1"
            ),
            {"name": original_name},
        ))


def get_pdf_diff(left_source_id: int, right_source_id: int):
    """Return cached pdf diff row for ordered pair if any."""
    with get_session() as session:
        return _row(session.execute(
            text(
                "SELECT * FROM pdf_diffs WHERE left_source_id = :l AND right_source_id = :r"
            ),
            {"l": left_source_id, "r": right_source_id},
        ))


def save_pdf_diff(left_source_id: int, right_source_id: int, left_pdf_id, right_pdf_id, local_path: str) -> int:
    """Upsert cached pdf diff and return id."""
    with get_session() as session:
        existing = _row(session.execute(
            text("SELECT id FROM pdf_diffs WHERE left_source_id = :l AND right_source_id = :r"),
            {"l": left_source_id, "r": right_source_id},
        ))
        if existing:
            session.execute(
                text(
                    "UPDATE pdf_diffs SET left_pdf_id=:lp, right_pdf_id=:rp, local_path=:path, "
                    "created_at=CURRENT_TIMESTAMP WHERE id=:id"
                ),
                {"lp": left_pdf_id, "rp": right_pdf_id, "path": str(local_path), "id": existing["id"]},
            )
            return int(existing["id"])
        result = session.execute(
            text(
                "INSERT INTO pdf_diffs (left_source_id, right_source_id, left_pdf_id, right_pdf_id, local_path) "
                "VALUES (:l, :r, :lp, :rp, :path)"
            ),
            {"l": left_source_id, "r": right_source_id, "lp": left_pdf_id, "rp": right_pdf_id, "path": str(local_path)},
        )
        return int(result.lastrowid or 0)


def delete_pdf_diff(diff_id: int) -> None:
    with get_session() as session:
        session.execute(text("DELETE FROM pdf_diffs WHERE id = :id"), {"id": diff_id})


# ============================================================
# Notifications
# ============================================================
def mark_notified(table: str, ids: list[int]) -> None:
    """Помечает обработанные/удалённые записи как отправленные."""
    if not ids:
        return
    if table not in ("processed_files", "deleted_files"):
        raise ValueError(f"Invalid table: {table}")
    params = {f"id{i}": value for i, value in enumerate(ids)}
    placeholders = ",".join(f":id{i}" for i in range(len(ids)))
    with get_session() as session:
        session.execute(
            text(f"UPDATE {table} SET notified = 1 WHERE id IN ({placeholders})"),
            params,
        )


# ============================================================
# test_conversions
# ============================================================
def add_test_conversion(
    source_path: str,
    source_name: str,
    source_ext: str,
    source_size: int,
    pdf_path: str | None,
    pdf_size: int,
    status: str,
    error: str | None,
    duration_ms: int,
    sha256: str | None = None,
    crc32: str | None = None,
) -> int:
    """Пишет строку истории конвертации/импорта."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO test_conversions
                (source_path, source_name, source_ext, source_size,
                 pdf_path, pdf_size, status, error, duration_ms, sha256, crc32)
                VALUES (:source_path, :source_name, :source_ext, :source_size,
                        :pdf_path, :pdf_size, :status, :error, :duration_ms,
                        :sha256, :crc32)
                """
            ),
            {
                "source_path": source_path,
                "source_name": source_name,
                "source_ext": source_ext,
                "source_size": source_size,
                "pdf_path": pdf_path,
                "pdf_size": pdf_size,
                "status": status,
                "error": error,
                "duration_ms": duration_ms,
                "sha256": sha256,
                "crc32": crc32,
            },
        )
        return int(result.lastrowid or 0)


def get_test_stats(limit: int = 50) -> list[dict]:
    """Последние записи журнала тестовой конвертации."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM test_conversions "
                    "ORDER BY id DESC LIMIT :limit"
                ),
                {"limit": limit},
            )
        )


def clear_test_conversions() -> None:
    """Очищает журнал перед полным пересчётом."""
    with get_session() as session:
        session.execute(text("DELETE FROM test_conversions"))


# ============================================================
# scan_runs / scan_files
# ============================================================
def start_scan_run(source: str = "manual", total: int | None = None) -> int:
    """Создаёт scan_run в статусе running и сразу фиксирует общий объём."""
    with get_session() as session:
        result = session.execute(
            text(
                "INSERT INTO scan_runs (source, status, total, heartbeat_at) "
                "VALUES (:source, 'running', :total, CURRENT_TIMESTAMP)"
            ),
            {"source": source, "total": max(0, int(total or 0)) or None},
        )
        return int(result.lastrowid or 0)


def touch_scan_run(run_id: int) -> bool:
    """Обновляет heartbeat активного запуска; False — запуск уже закрыт."""
    with get_session() as session:
        result = session.execute(
            text(
                "UPDATE scan_runs SET heartbeat_at = CURRENT_TIMESTAMP "
                "WHERE id = :id AND status = 'running'"
            ),
            {"id": run_id},
        )
        return bool(result.rowcount)


def get_active_scan_run() -> dict | None:
    """Возвращает незавершённый scan_run, если воркер жив (есть heartbeat)."""
    with get_session() as session:
        return _row(
            session.execute(
                text(
                    "SELECT * FROM scan_runs WHERE status = 'running' "
                    "AND COALESCE(heartbeat_at, started_at) "
                    "    >= datetime('now', :cutoff) "
                    "ORDER BY started_at DESC, id DESC LIMIT 1"
                ),
                {"cutoff": f"-{SCAN_HEARTBEAT_MINUTES} minutes"},
            )
        )


def get_last_scan_run() -> dict | None:
    """Возвращает самый свежий завершённый или запущенный scan_run."""
    with get_session() as session:
        return _row(
            session.execute(
                text(
                    "SELECT * FROM scan_runs "
                    "ORDER BY COALESCE(finished_at, started_at) DESC, id DESC LIMIT 1"
                )
            )
        )


def add_scan_file(
    run_id: int,
    original_name: str,
    path_in_seafile: str,
    action: str,
    status: str,
    pdf_name: str | None = None,
    error: str | None = None,
) -> int:
    """Добавляет результат одного файла к scan_run."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO scan_files
                (run_id, original_name, path_in_seafile, action, status,
                 pdf_name, error)
                VALUES (:run_id, :original_name, :path_in_seafile, :action,
                        :status, :pdf_name, :error)
                """
            ),
            {
                "run_id": run_id,
                "original_name": original_name,
                "path_in_seafile": path_in_seafile,
                "action": action,
                "status": status,
                "pdf_name": pdf_name,
                "error": error,
            },
        )
        # Каждый обработанный файл — признак жизни запуска: по heartbeat
        # расписание отличает долгий проход от зависшего.
        session.execute(
            text(
                "UPDATE scan_runs SET heartbeat_at = CURRENT_TIMESTAMP "
                "WHERE id = :id AND status = 'running'"
            ),
            {"id": run_id},
        )
        return int(result.lastrowid or 0)


def finish_scan_run(
    run_id: int, stats: dict, status: str | None = None, error: str | None = None
) -> None:
    """Закрывает scan_run и считает added/changed/converted по action."""
    total = int(stats.get("total", 0) or 0)
    failed = int(stats.get("failed", 0) or 0)
    # Если вызывающий не задал статус, выводим его из счётчиков.
    if status is None:
        if total == 0:
            status = "empty"
        elif failed:
            status = "partial"
        else:
            status = "success"
    with get_session() as session:
        row = _row(
            session.execute(
                text(
                    """
                    SELECT
                        SUM(CASE WHEN action = 'add'
                                 THEN 1 ELSE 0 END) AS added,
                        SUM(CASE WHEN action = 'edit'
                                 THEN 1 ELSE 0 END) AS changed,
                        SUM(CASE WHEN action = 'convert'
                                 THEN 1 ELSE 0 END) AS converted
                    FROM scan_files WHERE run_id = :run_id
                    """
                ),
                {"run_id": run_id},
            )
        )
        session.execute(
            text(
                """
                UPDATE scan_runs
                SET finished_at = CURRENT_TIMESTAMP, status = :status,
                    total = :total, success = :success, failed = :failed,
                    skipped = :skipped, copied = :copied,
                    added = :added, changed = :changed,
                    converted = :converted, error = :error
                WHERE id = :run_id
                """
            ),
            {
                "status": status,
                "total": total,
                "success": int(stats.get("success", 0) or 0),
                "failed": failed,
                "skipped": int(stats.get("skipped", 0) or 0),
                "copied": int(stats.get("copied", 0) or 0),
                "added": int((row or {}).get("added") or 0),
                "changed": int((row or {}).get("changed") or 0),
                "converted": int((row or {}).get("converted") or 0),
                "error": error,
                "run_id": run_id,
            },
        )


def get_scan_days(limit: int = 30, offset: int = 0) -> list[dict]:
    """Агрегирует scan_runs по локальным датам."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    """
                    SELECT
                        date(started_at, 'localtime') AS day,
                        MIN(started_at) AS first_at,
                        MAX(started_at) AS last_at,
                        COUNT(*) AS runs,
                        COALESCE(SUM(total), 0) AS total,
                        COALESCE(SUM(added), 0) AS added,
                        COALESCE(SUM(changed), 0) AS changed,
                        COALESCE(SUM(converted), 0) AS converted,
                        COALESCE(SUM(success), 0) AS success,
                        COALESCE(SUM(copied), 0) AS copied,
                        COALESCE(SUM(skipped), 0) AS skipped,
                        COALESCE(SUM(failed), 0) AS failed
                    FROM scan_runs
                    GROUP BY date(started_at, 'localtime')
                    ORDER BY day DESC
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {"limit": limit, "offset": offset},
            )
        )


def count_scan_days() -> int:
    """Число уникальных дней со сканированиями."""
    with get_session() as session:
        result = session.execute(
            text(
                "SELECT COUNT(DISTINCT date(started_at, 'localtime')) "
                "FROM scan_runs"
            )
        )
        return int(result.scalar() or 0)


def get_scan_day_summary(day: str) -> dict | None:
    """Суммарные счётчики всех запусков за указанный день."""
    with get_session() as session:
        return _row(
            session.execute(
                text(
                    """
                    SELECT
                        date(started_at, 'localtime') AS day,
                        MIN(started_at) AS first_at,
                        MAX(started_at) AS last_at,
                        COUNT(*) AS runs,
                        COALESCE(SUM(total), 0) AS total,
                        COALESCE(SUM(added), 0) AS added,
                        COALESCE(SUM(changed), 0) AS changed,
                        COALESCE(SUM(converted), 0) AS converted,
                        COALESCE(SUM(success), 0) AS success,
                        COALESCE(SUM(copied), 0) AS copied,
                        COALESCE(SUM(skipped), 0) AS skipped,
                        COALESCE(SUM(failed), 0) AS failed
                    FROM scan_runs
                    WHERE date(started_at, 'localtime') = :day
                    GROUP BY date(started_at, 'localtime')
                    """
                ),
                {"day": day},
            )
        )


def get_scan_runs_for_day(
    day: str, limit: int = 50, offset: int = 0
) -> list[dict]:
    """Запуски сканирования за день, новые сверху."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM scan_runs "
                    "WHERE date(started_at, 'localtime') = :day "
                    "ORDER BY started_at DESC, id DESC "
                    "LIMIT :limit OFFSET :offset"
                ),
                {"day": day, "limit": limit, "offset": offset},
            )
        )


def count_scan_runs_for_day(day: str) -> int:
    """Число запусков за день."""
    with get_session() as session:
        result = session.execute(
            text(
                "SELECT COUNT(*) FROM scan_runs "
                "WHERE date(started_at, 'localtime') = :day"
            ),
            {"day": day},
        )
        return int(result.scalar() or 0)


_SCAN_DAY_ACTION_ALIASES = {
    "added": "add",       # новый файл
    "changed": "edit",    # новая версия исходника
    "converted": "convert",  # PDF пересоздан без изменения исходника
}

_SCAN_DAY_SORT_COLUMNS = {
    "run_id": "f.run_id",
    "started_at": "r.started_at",
    "original_name": "f.original_name",
    "action": "f.action",
    "status": "f.status",
}


def _scan_day_file_filter(
    day: str, status: str | None = None, search: str | None = None
) -> tuple[str, dict]:
    """Возвращает общее WHERE и параметры для списка/счётчика файлов дня."""
    params: dict = {"day": day}
    clauses = ["date(r.started_at, 'localtime') = :day"]

    if status:
        action_parts: list[str] = []
        status_parts: list[str] = []
        for index, token in enumerate(
            part.strip() for part in status.split(",") if part.strip()
        ):
            if token in _SCAN_DAY_ACTION_ALIASES:
                key = f"action_{index}"
                params[key] = _SCAN_DAY_ACTION_ALIASES[token]
                action_parts.append(f"f.action = :{key}")
            else:
                key = f"file_status_{index}"
                params[key] = token
                status_parts.append(f"f.status = :{key}")
        parts = action_parts + status_parts
        if parts:
            clauses.append("(" + " OR ".join(parts) + ")")

    if search:
        params["search"] = search
        clauses.append(
            "(instr(lower(f.original_name), lower(:search)) > 0 "
            "OR instr(lower(coalesce(f.path_in_seafile, '')), lower(:search)) > 0)"
        )

    return " AND ".join(clauses), params


def _scan_day_file_order(sort_by: str | None, sort_order: str | None) -> str:
    """Безопасный ORDER BY для файлов дня."""
    column = _SCAN_DAY_SORT_COLUMNS.get(sort_by or "")
    if not column:
        return "r.started_at DESC, f.id DESC"
    direction = "ASC" if sort_order == "asc" else "DESC"
    return f"{column} {direction}, f.id DESC"


def get_scan_files_for_day(
    day: str,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    search: str | None = None,
    sort_by: str | None = None,
    sort_order: str | None = None,
) -> list[dict]:
    """Файлы скан. за день с фильтрами, поиском и сортировкой."""
    where, params = _scan_day_file_filter(day, status, search)
    params.update({"limit": limit, "offset": offset})
    order = _scan_day_file_order(sort_by, sort_order)
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    f"""
                    SELECT f.*, r.started_at, r.source
                    FROM scan_files f
                    JOIN scan_runs r ON r.id = f.run_id
                    WHERE {where}
                    ORDER BY {order}
                    LIMIT :limit OFFSET :offset
                    """
                ),
                params,
            )
        )


def count_scan_files_for_day(
    day: str, status: str | None = None, search: str | None = None
) -> int:
    """Считает файлы дня с теми же фильтрами, что и список."""
    where, params = _scan_day_file_filter(day, status, search)
    with get_session() as session:
        result = session.execute(
            text(
                f"""
                SELECT COUNT(*) FROM scan_files f
                JOIN scan_runs r ON r.id = f.run_id
                WHERE {where}
                """
            ),
            params,
        )
        return int(result.scalar() or 0)


def get_scan_run_by_id(run_id: int) -> dict | None:
    """Запуск сканирования по id."""
    with get_session() as session:
        return _row(
            session.execute(
                text("SELECT * FROM scan_runs WHERE id = :id"),
                {"id": run_id},
            )
        )


def get_scan_files_for_run(
    run_id: int, limit: int = 100, offset: int = 0
) -> list[dict]:
    """Постраничный список файлов запуска."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    "SELECT * FROM scan_files WHERE run_id = :id "
                    "ORDER BY id LIMIT :limit OFFSET :offset"
                ),
                {"id": run_id, "limit": limit, "offset": offset},
            )
        )


def count_scan_files_for_run(run_id: int) -> int:
    """Общее число файлов запуска."""
    with get_session() as session:
        result = session.execute(
            text("SELECT COUNT(*) FROM scan_files WHERE run_id = :id"),
            {"id": run_id},
        )
        return int(result.scalar() or 0)


def get_scan_file_by_id(file_id: int) -> dict | None:
    """Файл сканирования по id."""
    with get_session() as session:
        return _row(
            session.execute(
                text("SELECT * FROM scan_files WHERE id = :id"),
                {"id": file_id},
            )
        )


# ============================================================
# Aggregates / folders / search
# ============================================================
def get_counts() -> dict[str, int]:
    """Счётчики для вкладок/дашборда."""
    with get_session() as session:
        return {
            "processed": int(
                session.execute(text("SELECT COUNT(*) FROM processed_files")).scalar()
                or 0
            ),
            "recent": int(
                session.execute(
                    text(
                        "SELECT COUNT(*) FROM processed_files "
                        "WHERE created_at >= datetime('now','-1 day')"
                    )
                ).scalar()
                or 0
            ),
            "deleted": int(
                session.execute(text("SELECT COUNT(*) FROM deleted_files")).scalar()
                or 0
            ),
            "sources": int(
                session.execute(text("SELECT COUNT(*) FROM source_files")).scalar()
                or 0
            ),
            "scans": int(
                session.execute(text("SELECT COUNT(*) FROM scan_runs")).scalar()
                or 0
            ),
        }


def get_folders_total() -> int:
    """Число уникальных каталогов по всем таблицам."""
    folders: set[str] = set()
    with get_session() as session:
        for table in ("processed_files", "deleted_files", "source_files"):
            rows = session.execute(
                text(f"SELECT DISTINCT path_in_seafile FROM {table}")
            )
            for row in rows:
                folders.add(folder_of(row[0]))
    return len(folders)


# Подзапрос добавляет source_id последней версии к каждой строке processed_files.
SOURCE_ID_SQL = """
    SELECT p.*, (
        SELECT id FROM source_files s
        WHERE s.repo_id = p.repo_id AND s.path_in_seafile = p.path_in_seafile
        ORDER BY s.version_num DESC LIMIT 1
    ) AS source_id
    FROM processed_files p
"""


def fetch_rows_for_tab(tab: str, limit: int = 5000) -> list[dict]:
    """Возвращает строки для вкладки stats с жёстким верхним лимитом."""
    with get_session() as session:
        if tab == "processed":
            return _rows(
                session.execute(
                    text(
                        SOURCE_ID_SQL + " ORDER BY p.created_at DESC LIMIT :limit"
                    ),
                    {"limit": limit},
                )
            )
        if tab == "recent":
            return _rows(
                session.execute(
                    text(
                        SOURCE_ID_SQL
                        + " WHERE p.created_at >= datetime('now','-1 day')"
                        + " ORDER BY p.created_at DESC LIMIT :limit"
                    ),
                    {"limit": limit},
                )
            )
        if tab == "deleted":
            return _rows(
                session.execute(
                    text(
                        "SELECT * FROM deleted_files "
                        "ORDER BY deleted_at DESC LIMIT :limit"
                    ),
                    {"limit": limit},
                )
            )
        if tab == "sources":
            return _rows(
                session.execute(
                    text(
                        "SELECT * FROM source_files "
                        "ORDER BY path_in_seafile, version_num DESC "
                        "LIMIT :limit"
                    ),
                    {"limit": limit},
                )
            )
        return []


def get_folder_counts(tab: str) -> list[tuple[str, int]]:
    """Считает файлы по каталогам, включая вложенные."""
    table = {
        "processed": "processed_files",
        "recent": "processed_files",
        "deleted": "deleted_files",
        "sources": "source_files",
    }.get(tab)
    if not table:
        return []
    where = (
        "WHERE created_at >= datetime('now','-1 day')"
        if tab == "recent"
        else ""
    )
    with get_session() as session:
        rows = _rows(
            session.execute(
                text(
                    f"SELECT path_in_seafile, COUNT(*) AS cnt FROM {table} "
                    f"{where} GROUP BY path_in_seafile"
                )
            )
        )
    direct: dict[str, int] = {}
    for row in rows:
        folder = folder_of(row["path_in_seafile"])
        direct[folder] = direct.get(folder, 0) + int(row["cnt"] or 0)

    # Для родительского каталога суммируем счётчики всех вложенных каталогов.
    counts: dict[str, int] = {}
    for folder, own in direct.items():
        total = own
        if folder != "/":
            prefix = folder.rstrip("/") + "/"
            total += sum(
                cnt for other, cnt in direct.items() if other.startswith(prefix)
            )
        counts[folder] = total
    return sorted(counts.items(), key=lambda item: item[0].lower())


def search_processed_count(query: str) -> int:
    """Счётчик совпадений поиска по обработанным файлам."""
    with get_session() as session:
        result = session.execute(
            text(
                "SELECT COUNT(*) FROM processed_files "
                "WHERE original_name LIKE :like"
            ),
            {"like": f"%{query}%"},
        )
        return int(result.scalar() or 0)


def search_processed(query: str, limit: int, offset: int) -> list[dict]:
    """Постраничный поиск по обработанным файлам."""
    with get_session() as session:
        return _rows(
            session.execute(
                text(
                    SOURCE_ID_SQL
                    + " WHERE p.original_name LIKE :like"
                    + " ORDER BY p.created_at DESC LIMIT :limit OFFSET :offset"
                ),
                {"like": f"%{query}%", "limit": limit, "offset": offset},
            )
        )


def search_sources_count(query: str) -> int:
    """Счётчик уникальных путей в поиске исходников."""
    with get_session() as session:
        result = session.execute(
            text(
                "SELECT COUNT(DISTINCT path_in_seafile) FROM source_files "
                "WHERE original_name LIKE :like"
            ),
            {"like": f"%{query}%"},
        )
        return int(result.scalar() or 0)


def search_source_groups(query: str, limit: int, offset: int) -> list[list[dict]]:
    """Поиск исходников с группировкой версий по path_in_seafile."""
    with get_session() as session:
        paths = session.execute(
            text(
                """
                SELECT path_in_seafile FROM source_files
                WHERE original_name LIKE :like
                GROUP BY path_in_seafile
                ORDER BY MIN(original_name) COLLATE NOCASE
                LIMIT :limit OFFSET :offset
                """
            ),
            {"like": f"%{query}%", "limit": limit, "offset": offset},
        ).fetchall()
        path_list = [row[0] for row in paths]
        if not path_list:
            return []
        # Собираем все версии найденных путей, сохраняя порядок выдачи поиска.
        params = {f"p{i}": value for i, value in enumerate(path_list)}
        placeholders = ",".join(f":p{i}" for i in range(len(path_list)))
        rows = _rows(
            session.execute(
                text(
                    f"SELECT * FROM source_files "
                    f"WHERE path_in_seafile IN ({placeholders}) "
                    "ORDER BY path_in_seafile, version_num DESC"
                ),
                params,
            )
        )
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["path_in_seafile"]].append(row)
    return [groups[path] for path in path_list if path in groups]


def group_sources(rows: list[dict]) -> list[list[dict]]:
    """Группирует строки source_files по пути файла."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["path_in_seafile"]].append(row)
    return list(groups.values())


def list_source_groups(
    limit: int = 100,
    offset: int = 0,
    sort: str = "name",
    folder: str | None = None,
) -> tuple[int, list[list[dict]]]:
    """Пагинация и сортировка сгруппированных версий исходников."""
    rows = fetch_rows_for_tab("sources", limit=5000)
    if folder:
        rows = [row for row in rows if in_folder(row["path_in_seafile"], folder)]
    groups = group_sources(rows)

    if sort == "folder":
        groups.sort(
            key=lambda versions: (
                folder_of(versions[0]["path_in_seafile"]).casefold(),
                (versions[0]["original_name"] or "").casefold(),
            )
        )
    elif sort == "versions":
        groups.sort(key=len, reverse=True)
    elif sort == "date":
        groups.sort(
            key=lambda versions: versions[0]["created_at"] or "", reverse=True
        )
    elif sort == "size":
        groups.sort(
            key=lambda versions: versions[0]["file_size"] or 0, reverse=True
        )
    else:
        groups.sort(
            key=lambda versions: (versions[0]["original_name"] or "").casefold()
        )
    return len(groups), groups[offset:offset + limit]


# ============================================================
# Email log
# ============================================================
def _email_log_where(
    status: str | None, reason: str | None, mail_type: str | None
) -> tuple[str, dict]:
    """Собирает WHERE и параметры для фильтрации журнала писем."""
    clauses: list[str] = []
    params: dict[str, object] = {}
    if status:
        clauses.append("status = :status")
        params["status"] = status
    if reason:
        clauses.append("reason = :reason")
        params["reason"] = reason
    if mail_type:
        clauses.append("mail_type = :mail_type")
        params["mail_type"] = mail_type
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def add_email_log(
    status: str,
    reason: str,
    recipients: str | None = None,
    subject: str | None = None,
    details: str | None = None,
    error: str | None = None,
    attachments: int = 0,
    mail_type: str = "unscheduled",
    message_body: str | None = None,
) -> int:
    """Добавляет запись о попытке отправки письма (включая пропуски)."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO email_log
                (status, reason, mail_type, recipients, subject, message_body,
                 details, error, attachments)
                VALUES (:status, :reason, :mail_type, :recipients, :subject,
                        :message_body, :details, :error, :attachments)
                """
            ),
            {
                "status": status,
                "reason": reason,
                "mail_type": mail_type,
                "recipients": recipients,
                "subject": subject,
                "message_body": message_body,
                "details": details,
                "error": error,
                "attachments": attachments,
            },
        )
        return int(result.lastrowid or 0)


def count_email_logs(
    status: str | None = None,
    reason: str | None = None,
    mail_type: str | None = None,
) -> int:
    """Считает записи журнала писем с учётом фильтров."""
    where, params = _email_log_where(status, reason, mail_type)
    with get_session() as session:
        return int(session.execute(
            text(f"SELECT COUNT(*) FROM email_log{where}"), params
        ).scalar_one())


def list_email_logs(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    reason: str | None = None,
    mail_type: str | None = None,
) -> list[dict]:
    """Возвращает последние попытки отправки писем с пагинацией."""
    where, params = _email_log_where(status, reason, mail_type)
    params["limit"] = max(1, min(int(limit), 500))
    params["offset"] = max(0, int(offset))
    with get_session() as session:
        return _rows(session.execute(
            text(
                f"SELECT * FROM email_log{where} "
                "ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        ))


# ============================================================
# Settings change log
# ============================================================
def add_settings_change(scope: str, changes: dict, source: str | None = None) -> int:
    """Фиксирует фактические изменения настроек: ключ -> старое/новое значение."""
    with get_session() as session:
        result = session.execute(
            text(
                """
                INSERT INTO settings_change_log (scope, source, changes)
                VALUES (:scope, :source, :changes)
                """
            ),
            {
                "scope": scope,
                "source": source,
                "changes": json.dumps(changes, ensure_ascii=False),
            },
        )
        return int(result.lastrowid or 0)


def count_settings_changes(scope: str | None = None) -> int:
    """Считает записи журнала изменений настроек."""
    where = " WHERE scope = :scope" if scope else ""
    with get_session() as session:
        return int(session.execute(
            text(f"SELECT COUNT(*) FROM settings_change_log{where}"),
            {"scope": scope} if scope else {},
        ).scalar_one())


def list_settings_changes(
    limit: int = 50, offset: int = 0, scope: str | None = None
) -> list[dict]:
    """Возвращает последние изменения настроек с пагинацией."""
    where = " WHERE scope = :scope" if scope else ""
    params: dict[str, object] = {
        "limit": max(1, min(int(limit), 500)),
        "offset": max(0, int(offset)),
    }
    if scope:
        params["scope"] = scope
    with get_session() as session:
        return _rows(session.execute(
            text(
                f"SELECT * FROM settings_change_log{where} "
                "ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        ))
