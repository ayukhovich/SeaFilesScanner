"""
Telegram-бот БЕЗ Seafile.
Работает только с локальной БД (bot.db) и файлами на диске.

Команды:
    /start    — регистрация chat_id
    /stats    — статистика: изменённые / за день / удалённые / исходники (по папкам)
    /sources  — список исходников по папкам
    /search   — поиск по имени файла
    /reports  — периодический / утренний / вечерний отчёт

Кнопки:
    st_*      — вкладки статистики
    fl_*      — список папок
    f_*       — выбор папки
    pg_*      — страницы файлов
    dl_{id}   — скачать PDF из processed_files
    src_{id}  — скачать исходник из source_files
    spdf_{id} — скачать PDF по исходнику
    ver_{id}  — страница версий файла
    mail_{id} — отправить версию (исходник + PDF) на email
    mailall_{id} — отправить все версии файла на email
"""
import logging
import posixpath
import secrets
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    FSInputFile, InputRichMessage,
)

from settings import settings, resolve_local_path
from database import (
    get_db, get_source_by_id, add_tg_user,
    count_scan_days, get_scan_day_summary, get_scan_days,
    count_scan_runs_for_day, get_scan_runs_for_day,
    count_scan_files_for_day, get_scan_files_for_day,
)
from email_sender import send_source_version, send_processed_file

logger = logging.getLogger(__name__)
router = Router()

TAB_LABELS = {
    "processed": "📥 Изменённые",
    "recent": "🕐 За последний день",
    "deleted": "🗑 Удалённые",
    "sources": "📂 Исходники",
}
TAB_SHORT = {"processed": "p", "recent": "r", "deleted": "d", "sources": "s"}
SHORT_TAB = {v: k for k, v in TAB_SHORT.items()}
PAGE_SIZE = 10
FOLDER_PAGE_SIZE = 8
SEARCH_PAGE_SIZE = 10
VERSION_PAGE_SIZE = 10
SORT_LABELS = {
    "date": "дата",
    "name": "имя",
    "folder": "папка",
    "action": "действие",
    "versions": "версии",
    "size": "размер",
}
SORT_MODES = {
    "processed": ["date", "name", "folder", "action"],
    "recent": ["date", "name", "folder", "action"],
    "deleted": ["date", "name", "folder"],
    "sources": ["name", "folder", "versions", "date", "size"],
}
_search_waiting: set[int] = set()
_search_cache: dict[str, str] = {}


# ============================================================
# Утилиты
# ============================================================
def _local_dt(value) -> str:
    if not value:
        return "—"
    text = str(value)[:19].replace("T", " ")
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text


def _human_size(size) -> str:
    if not size:
        return "0 B"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _folder_of(path_in_seafile: str | None) -> str:
    if not path_in_seafile:
        return "/"
    folder = posixpath.dirname(str(path_in_seafile).replace("\\", "/"))
    return "/" if folder in (".", "") else folder


def _short(text, limit: int = 40) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _esc(value) -> str:
    return escape(str(value or ""), quote=False)


def _btn(text: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def _cell(value, limit: int | None = None) -> str:
    text = _short(value, limit) if limit else str(value or "")
    return text.replace("\r", " ").replace("\n", " ")


def _rich_table(headers, rows, aligns=None) -> str:
    parts = ["<table bordered striped compact>"]
    parts.append(
        "<tr>" + "".join(f"<th>{_esc(h)}</th>" for h in headers) + "</tr>"
    )
    for row in rows:
        cells = []
        for i, value in enumerate(row):
            align = ""
            if aligns and i < len(aligns) and aligns[i]:
                align = f' align="{aligns[i]}"'
            cells.append(f"<td{align}>{_esc(value)}</td>")
        parts.append("<tr>" + "".join(cells) + "</tr>")
    parts.append("</table>")
    return "".join(parts)


def _rich(html: str) -> InputRichMessage:
    return InputRichMessage(html=html)


async def _send_rich(message: Message, html: str, kb=None):
    await message.bot.send_rich_message(
        chat_id=message.chat.id,
        rich_message=_rich(html),
        reply_markup=kb,
    )


async def _edit_rich(message: Message, html: str, kb=None):
    try:
        await message.edit_text(rich_message=_rich(html), reply_markup=kb)
    except Exception:
        await _send_rich(message, html, kb)


def _remember_search(query: str) -> str:
    search_id = secrets.token_hex(5)
    _search_cache[search_id] = query
    if len(_search_cache) > 200:
        _search_cache.pop(next(iter(_search_cache)))
    return search_id


def _paginate(items, page: int, page_size: int):
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    start = page * page_size
    return items[start:start + page_size], page, pages


def _counts(conn) -> dict[str, int]:
    return {
        "processed": conn.execute("SELECT COUNT(*) FROM processed_files").fetchone()[0],
        "recent": conn.execute(
            "SELECT COUNT(*) FROM processed_files WHERE created_at >= datetime('now','-1 day')"
        ).fetchone()[0],
        "deleted": conn.execute("SELECT COUNT(*) FROM deleted_files").fetchone()[0],
        "sources": conn.execute("SELECT COUNT(*) FROM source_files").fetchone()[0],
        "scans": conn.execute("SELECT COUNT(*) FROM scan_runs").fetchone()[0],
    }


def _folders_total(conn) -> int:
    folders = set()
    for table in ("processed_files", "deleted_files", "source_files"):
        for r in conn.execute(f"SELECT DISTINCT path_in_seafile FROM {table}"):
            folders.add(_folder_of(r["path_in_seafile"]))
    return len(folders)


def _fetch_rows(conn, tab: str):
    source_id_sql = """
        SELECT p.*, (
            SELECT id FROM source_files s
            WHERE s.repo_id = p.repo_id AND s.path_in_seafile = p.path_in_seafile
            ORDER BY s.version_num DESC LIMIT 1
        ) AS source_id
        FROM processed_files p
    """
    if tab == "processed":
        return conn.execute(
            source_id_sql + " ORDER BY p.created_at DESC LIMIT 5000"
        ).fetchall()
    if tab == "recent":
        return conn.execute(
            source_id_sql
            + " WHERE p.created_at >= datetime('now','-1 day')"
            + " ORDER BY p.created_at DESC LIMIT 5000"
        ).fetchall()
    if tab == "deleted":
        return conn.execute(
            "SELECT * FROM deleted_files ORDER BY deleted_at DESC LIMIT 5000"
        ).fetchall()
    if tab == "sources":
        return conn.execute(
            "SELECT * FROM source_files ORDER BY path_in_seafile, version_num DESC LIMIT 5000"
        ).fetchall()
    return []


def _folder_counts(conn, tab: str):
    table = {
        "processed": "processed_files",
        "recent": "processed_files",
        "deleted": "deleted_files",
        "sources": "source_files",
    }.get(tab)
    if not table:
        return []
    where = "WHERE created_at >= datetime('now','-1 day')" if tab == "recent" else ""
    rows = conn.execute(
        f"SELECT path_in_seafile, COUNT(*) AS cnt FROM {table} {where} "
        f"GROUP BY path_in_seafile"
    ).fetchall()
    direct: dict[str, int] = {}
    for r in rows:
        folder = _folder_of(r["path_in_seafile"])
        direct[folder] = direct.get(folder, 0) + int(r["cnt"] or 0)

    counts: dict[str, int] = {}
    for folder, own in direct.items():
        total = own
        if folder != "/":
            prefix = folder.rstrip("/") + "/"
            total += sum(
                cnt for other, cnt in direct.items()
                if other.startswith(prefix)
            )
        counts[folder] = total
    return sorted(counts.items(), key=lambda item: item[0].lower())


def _filter_rows(rows, folder: str | None):
    if not folder:
        return rows
    prefix = folder.rstrip("/") + "/"
    result = []
    for r in rows:
        current = _folder_of(r["path_in_seafile"])
        if current == folder or (folder != "/" and current.startswith(prefix)):
            result.append(r)
    return result


def _default_sort(tab: str) -> str:
    return "name" if tab == "sources" else "date"


def _sort_rows(rows, tab: str, mode: str):
    if mode == "name":
        return sorted(
            rows, key=lambda r: (r["original_name"] or "").casefold()
        )
    if mode == "folder":
        return sorted(
            rows,
            key=lambda r: (
                _folder_of(r["path_in_seafile"]).casefold(),
                (r["original_name"] or "").casefold(),
            ),
        )
    if mode == "action":
        return sorted(
            rows,
            key=lambda r: (
                (r["action"] or "").casefold(),
                r["created_at"] or "",
            ),
            reverse=True,
        )
    date_field = "deleted_at" if tab == "deleted" else "created_at"
    return sorted(rows, key=lambda r: r[date_field] or "", reverse=True)


def _sort_source_files(files, mode: str):
    if mode == "folder":
        return sorted(
            files,
            key=lambda versions: (
                _folder_of(versions[0]["path_in_seafile"]).casefold(),
                (versions[0]["original_name"] or "").casefold(),
            ),
        )
    if mode == "versions":
        return sorted(files, key=lambda versions: len(versions), reverse=True)
    if mode == "date":
        return sorted(
            files,
            key=lambda versions: versions[0]["created_at"] or "",
            reverse=True,
        )
    if mode == "size":
        return sorted(
            files,
            key=lambda versions: versions[0]["file_size"] or 0,
            reverse=True,
        )
    return sorted(
        files, key=lambda versions: (versions[0]["original_name"] or "").casefold()
    )


def _folder_title(tab: str, folder: str | None, rows) -> str:
    title = TAB_LABELS[tab]
    if folder:
        title += f" · 📁 {_short(folder, 55)}"
        if any(_folder_of(r["path_in_seafile"]) != folder for r in rows):
            title += " (включая подпапки)"
    return title


def _pdf_for_source(source_row) -> Path | None:
    if not source_row:
        return None
    with get_db() as conn:
        row = conn.execute(
            "SELECT local_path FROM processed_files WHERE path_in_seafile = ? "
            "ORDER BY id DESC LIMIT 1",
            (source_row["path_in_seafile"],),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT local_path FROM processed_files WHERE original_name = ? "
                "ORDER BY id DESC LIMIT 1",
                (source_row["original_name"],),
            ).fetchone()
    local = resolve_local_path(row["local_path"]) if row else None
    return local if local and local.exists() else None


def _header(counts: dict[str, int], folders_total: int) -> str:
    return (
        "<p>📊 <b>Статистика</b><br>"
        f"Папок: {folders_total} · изменено: {counts['processed']} · "
        f"за день: {counts['recent']} · удалено: {counts['deleted']} · "
        f"исходников: {counts['sources']} · сканирований: {counts['scans']}</p>"
    )


def _tab_keyboard(tab: str, counts: dict[str, int]):
    def label(key: str) -> str:
        mark = "✅ " if tab == key else ""
        return f"{mark}{TAB_LABELS[key]} ({counts[key]})"

    return [
        [_btn(label("processed"), "st_processed"), _btn(label("recent"), "st_recent")],
        [_btn(label("deleted"), "st_deleted"), _btn(label("sources"), "st_sources")],
        [_btn("🔎 Сканирования", "scan_days_0")],
    ]


def _nav_row(short: str, folder_idx: int, page: int, pages: int, sort_mode: str):
    row = []
    if page > 0:
        row.append(_btn("⬅️ Назад", f"pg_{short}_{folder_idx}_{page - 1}_{sort_mode}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(
            _btn("Посмотреть далее ➡️",
                 f"pg_{short}_{folder_idx}_{page + 1}_{sort_mode}")
        )
    return row


def _folder_nav_row(short: str, page: int, pages: int, sort_mode: str):
    row = []
    if page > 0:
        row.append(_btn("◀️", f"fl_{short}_{page - 1}_{sort_mode}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(_btn("▶️", f"fl_{short}_{page + 1}_{sort_mode}"))
    return row


def _version_nav_row(src_id: int, page: int, pages: int):
    row = []
    if page > 0:
        row.append(_btn("⬅️ Назад", f"vpg_{src_id}_{page - 1}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(
            _btn("Посмотреть далее ➡️", f"vpg_{src_id}_{page + 1}")
        )
    return row


def _render_folders(tab: str, folder_counts, page: int, counts, folders_total: int,
                    sort_mode: str):
    short = TAB_SHORT[tab]
    items, page, pages = _paginate(folder_counts, page, FOLDER_PAGE_SIZE)
    text = _header(counts, folders_total)
    text += f"<h3>📁 Папки · {_esc(TAB_LABELS[tab])}</h3>"
    if not folder_counts:
        text += "<p><i>Нет папок.</i></p>"
    else:
        text += (
            f"<p>Всего: {len(folder_counts)} · "
            f"стр. {page + 1}/{pages}</p>"
        )

    kb_rows = _tab_keyboard(tab, counts)
    start_idx = page * FOLDER_PAGE_SIZE
    for offset, (folder, cnt) in enumerate(items):
        idx = start_idx + offset
        kb_rows.append([
            _btn(f"📁 {_short(folder, 45)} ({cnt})",
                 f"f_{short}_{idx}_{sort_mode}")
        ])
    if folder_counts:
        kb_rows.append(_folder_nav_row(short, page, pages, sort_mode))
    kb_rows.append([_btn("⬅️ К файлам", f"pg_{short}_-1_0_{sort_mode}")])
    return text, kb_rows


def _render_processed_files(tab: str, rows, folder, folder_idx: int, page: int,
                            counts, folders_total: int, sort_mode: str):
    short = TAB_SHORT[tab]
    rows = _sort_rows(rows, tab, sort_mode)
    items, page, pages = _paginate(rows, page, PAGE_SIZE)
    text = _header(counts, folders_total)
    text += f"<h3>{_esc(_folder_title(tab, folder, rows))}</h3>"
    if not rows:
        text += "<p><i>Нет файлов.</i></p>"
    else:
        text += _rich_table(
            ["ID", "Файл", "Папка", "Действие", "Дата"],
            [
                [
                    r["id"],
                    _cell(r["original_name"], 32),
                    _cell(_folder_of(r["path_in_seafile"]), 28),
                    _cell(r["action"]),
                    _cell((r["created_at"] or "")[:16]),
                ]
                for r in items
            ],
            aligns=["right", "left", "left", "left", "left"],
        )
        text += (
            f"<p>Стр. {page + 1}/{pages} · "
            f"всего: {len(rows)}</p>"
        )

    kb_rows = _tab_keyboard(tab, counts)
    for r in items:
        buttons = [_btn(f"📥 PDF #{r['id']}", f"dl_{r['id']}")]
        if r["source_id"]:
            buttons.append(_btn(f"📄 Исходник #{r['id']}", f"src_{r['source_id']}"))
        buttons.append(_btn(f"📧 #{r['id']}", f"mailp_{r['id']}"))
        kb_rows.append(buttons)
    if rows:
        kb_rows.append(_nav_row(short, folder_idx, page, pages, sort_mode))
    modes = SORT_MODES[tab]
    next_mode = modes[(modes.index(sort_mode) + 1) % len(modes)]
    kb_rows.append([
        _btn(f"🔀 Сортировка: {SORT_LABELS[sort_mode]}",
             f"sort_{short}_{next_mode}_{folder_idx}")
    ])
    kb_rows.append([
        _btn("📁 Папки", f"fl_{short}_0_{sort_mode}"),
        _btn("🔍 Поиск", "search"),
    ])
    if folder:
        kb_rows.append([
            _btn("⬅️ Все файлы", f"pg_{short}_-1_0_{sort_mode}")
        ])
    return text, kb_rows


def _render_deleted_files(tab: str, rows, folder, folder_idx: int, page: int,
                          counts, folders_total: int, sort_mode: str):
    short = TAB_SHORT[tab]
    rows = _sort_rows(rows, tab, sort_mode)
    items, page, pages = _paginate(rows, page, PAGE_SIZE)
    text = _header(counts, folders_total)
    text += f"<h3>{_esc(_folder_title(tab, folder, rows))}</h3>"
    if not rows:
        text += "<p><i>Нет удалённых файлов.</i></p>"
    else:
        text += _rich_table(
            ["ID", "Имя", "Папка", "Дата"],
            [
                [
                    r["id"],
                    _cell(r["original_name"], 40),
                    _cell(_folder_of(r["path_in_seafile"]), 30),
                    _cell((r["deleted_at"] or "")[:16]),
                ]
                for r in items
            ],
            aligns=["right", "left", "left", "left"],
        )
        text += (
            f"<p>Стр. {page + 1}/{pages} · "
            f"всего: {len(rows)}</p>"
        )

    kb_rows = _tab_keyboard(tab, counts)
    if rows:
        kb_rows.append(_nav_row(short, folder_idx, page, pages, sort_mode))
    modes = SORT_MODES[tab]
    next_mode = modes[(modes.index(sort_mode) + 1) % len(modes)]
    kb_rows.append([
        _btn(f"🔀 Сортировка: {SORT_LABELS[sort_mode]}",
             f"sort_{short}_{next_mode}_{folder_idx}")
    ])
    kb_rows.append([
        _btn("📁 Папки", f"fl_{short}_0_{sort_mode}"),
        _btn("🔍 Поиск", "search"),
    ])
    if folder:
        kb_rows.append([
            _btn("⬅️ Все файлы", f"pg_{short}_-1_0_{sort_mode}")
        ])
    return text, kb_rows


def _render_source_files(tab: str, rows, folder, folder_idx: int, page: int,
                         counts, folders_total: int, sort_mode: str):
    short = TAB_SHORT[tab]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["path_in_seafile"], []).append(r)
    files = _sort_source_files(list(groups.values()), sort_mode)

    items, page, pages = _paginate(files, page, PAGE_SIZE)
    text = _header(counts, folders_total)
    text += f"<h3>{_esc(_folder_title(tab, folder, rows))}</h3>"
    if not files:
        text += "<p><i>Нет исходников.</i></p>"
    else:
        text += _rich_table(
            ["ID", "Файл", "Папка", "Вер.", "Посл.", "Дата"],
            [
                [
                    versions[0]["id"],
                    _cell(versions[0]["original_name"], 28),
                    _cell(_folder_of(versions[0]["path_in_seafile"]), 20),
                    len(versions),
                    f"v{versions[0]['version_num'] or '?'}",
                    _cell((versions[0]["created_at"] or "")[:16]),
                ]
                for versions in items
            ],
            aligns=["right", "left", "left", "right", "right", "left"],
        )
        text += (
            f"<p>Стр. {page + 1}/{pages} · "
            f"файлов: {len(files)}</p>"
        )

    kb_rows = _tab_keyboard(tab, counts)
    for versions in items:
        latest = versions[0]
        name = _short(latest["original_name"], 22)
        buttons = [_btn(f"📂 Версии: {name}", f"ver_{latest['id']}")]
        if _pdf_for_source(latest):
            buttons.append(_btn("📥 PDF", f"spdf_{latest['id']}"))
        kb_rows.append(buttons)
    if files:
        kb_rows.append(_nav_row(short, folder_idx, page, pages, sort_mode))
    modes = SORT_MODES[tab]
    next_mode = modes[(modes.index(sort_mode) + 1) % len(modes)]
    kb_rows.append([
        _btn(f"🔀 Сортировка: {SORT_LABELS[sort_mode]}",
             f"sort_{short}_{next_mode}_{folder_idx}")
    ])
    kb_rows.append([
        _btn("📁 Папки", f"fl_{short}_0_{sort_mode}"),
        _btn("🔍 Поиск", "search"),
    ])
    if folder:
        kb_rows.append([
            _btn("⬅️ Все файлы", f"pg_{short}_-1_0_{sort_mode}")
        ])
    return text, kb_rows


def _render_files(tab: str, rows, folder, folder_idx: int, page: int,
                  counts, folders_total: int, sort_mode: str):
    if tab in ("processed", "recent"):
        return _render_processed_files(
            tab, rows, folder, folder_idx, page, counts, folders_total, sort_mode
        )
    if tab == "deleted":
        return _render_deleted_files(
            tab, rows, folder, folder_idx, page, counts, folders_total, sort_mode
        )
    return _render_source_files(
        tab, rows, folder, folder_idx, page, counts, folders_total, sort_mode
    )


async def _render_stats(message: Message, tab: str = "processed", edit: bool = False,
                        folder_idx: int = -1, page: int = 0, view: str = "files",
                        sort_mode: str | None = None):
    if tab not in TAB_LABELS:
        tab = "processed"
    modes = SORT_MODES[tab]
    if sort_mode not in modes:
        sort_mode = _default_sort(tab)

    with get_db() as conn:
        counts = _counts(conn)
        folders_total = _folders_total(conn)
        rows = _fetch_rows(conn, tab)
        folder_counts = _folder_counts(conn, tab)

    folder_list = [folder for folder, _ in folder_counts]
    folder = folder_list[folder_idx] if 0 <= folder_idx < len(folder_list) else None
    if folder is None:
        folder_idx = -1

    if view == "folders":
        text, kb_rows = _render_folders(
            tab, folder_counts, page, counts, folders_total, sort_mode
        )
    else:
        filtered = _filter_rows(rows, folder)
        text, kb_rows = _render_files(
            tab, filtered, folder, folder_idx, page, counts, folders_total, sort_mode
        )

    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, text, kb)
    else:
        await _send_rich(message, text, kb)


def _search_processed_count(conn, query: str) -> int:
    like = f"%{query}%"
    return conn.execute(
        "SELECT COUNT(*) FROM processed_files WHERE original_name LIKE ?",
        (like,),
    ).fetchone()[0]


def _search_processed(conn, query: str, page: int = 0):
    like = f"%{query}%"
    return conn.execute(
        """
        SELECT p.*, (
            SELECT id FROM source_files s
            WHERE s.repo_id = p.repo_id AND s.path_in_seafile = p.path_in_seafile
            ORDER BY s.version_num DESC LIMIT 1
        ) AS source_id
        FROM processed_files p
        WHERE p.original_name LIKE ?
        ORDER BY p.created_at DESC LIMIT ? OFFSET ?
        """,
        (like, SEARCH_PAGE_SIZE, page * SEARCH_PAGE_SIZE),
    ).fetchall()


def _search_sources_count(conn, query: str) -> int:
    like = f"%{query}%"
    return conn.execute(
        "SELECT COUNT(DISTINCT path_in_seafile) FROM source_files "
        "WHERE original_name LIKE ?",
        (like,),
    ).fetchone()[0]


def _search_sources(conn, query: str, page: int = 0):
    like = f"%{query}%"
    paths = conn.execute(
        """
        SELECT path_in_seafile FROM source_files
        WHERE original_name LIKE ?
        GROUP BY path_in_seafile
        ORDER BY MIN(original_name) COLLATE NOCASE
        LIMIT ? OFFSET ?
        """,
        (like, SEARCH_PAGE_SIZE, page * SEARCH_PAGE_SIZE),
    ).fetchall()
    path_list = [r["path_in_seafile"] for r in paths]
    if not path_list:
        return []
    placeholders = ",".join("?" for _ in path_list)
    rows = conn.execute(
        f"""
        SELECT * FROM source_files
        WHERE path_in_seafile IN ({placeholders})
        ORDER BY path_in_seafile, version_num DESC
        """,
        path_list,
    ).fetchall()
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["path_in_seafile"], []).append(r)
    return [groups[path] for path in path_list if path in groups]


async def _render_search(message: Message, query: str, page: int = 0,
                         edit: bool = False, search_id: str | None = None):
    query = (query or "").strip()
    if not query:
        await message.answer("🔍 Введите часть имени файла.")
        return

    with get_db() as conn:
        p_total = _search_processed_count(conn, query)
        s_total = _search_sources_count(conn, query)
        pages = max(
            1,
            (p_total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE,
            (s_total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE,
        )
        page = max(0, min(int(page), pages - 1))
        processed = _search_processed(conn, query, page)
        source_files = _search_sources(conn, query, page)

    if p_total == 0 and s_total == 0:
        await _send_rich(
            message,
            f"<p>🔍 Ничего не найдено: <b>{_esc(query)}</b></p>",
        )
        return

    if search_id is None:
        search_id = _remember_search(query)

    parts = [
        f"<h3>🔍 Поиск: {_esc(query)}</h3>",
        (
            f"<p>Стр. {page + 1}/{pages} · изменённых: {p_total} · "
            f"исходников: {s_total}</p>"
        ),
    ]
    kb_rows = []

    if processed:
        parts.append("<h4>📥 Изменённые</h4>")
        parts.append(_rich_table(
            ["ID", "Файл", "Папка", "Дата"],
            [
                [
                    r["id"],
                    _cell(r["original_name"], 32),
                    _cell(_folder_of(r["path_in_seafile"]), 28),
                    _cell((r["created_at"] or "")[:16]),
                ]
                for r in processed
            ],
            aligns=["right", "left", "left", "left"],
        ))
        for r in processed:
            buttons = [_btn(f"📥 PDF #{r['id']}", f"dl_{r['id']}")]
            if r["source_id"]:
                buttons.append(
                    _btn(f"📄 Исходник #{r['id']}", f"src_{r['source_id']}")
                )
            buttons.append(_btn(f"📧 #{r['id']}", f"mailp_{r['id']}"))
            kb_rows.append(buttons)

    if source_files:
        parts.append("<h4>📂 Исходники</h4>")
        parts.append(_rich_table(
            ["ID", "Файл", "Папка", "Вер.", "Посл."],
            [
                [
                    versions[0]["id"],
                    _cell(versions[0]["original_name"], 28),
                    _cell(_folder_of(versions[0]["path_in_seafile"]), 20),
                    len(versions),
                    f"v{versions[0]['version_num'] or '?'}",
                ]
                for versions in source_files
            ],
            aligns=["right", "left", "left", "right", "right"],
        ))
        for versions in source_files:
            latest = versions[0]
            name = _short(latest["original_name"], 22)
            buttons = [_btn(f"📂 Версии: {name}", f"ver_{latest['id']}")]
            if _pdf_for_source(latest):
                buttons.append(_btn("📥 PDF", f"spdf_{latest['id']}"))
            kb_rows.append(buttons)

    nav = []
    if page > 0:
        nav.append(_btn("⬅️ Назад", f"srch_{search_id}_{page - 1}"))
    nav.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        nav.append(
            _btn("Посмотреть далее ➡️", f"srch_{search_id}_{page + 1}")
        )
    kb_rows.append(nav)

    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    html = "".join(parts)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


# ============================================================
# Сканирования
# ============================================================
def _scan_nav_row(prefix: str, page: int, pages: int):
    row = []
    if page > 0:
        row.append(_btn("⬅️ Назад", f"{prefix}_{page - 1}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(_btn("Посмотреть далее ➡️", f"{prefix}_{page + 1}"))
    return row


def _scan_status(value) -> str:
    return {
        "success": "✅ добавлен",
        "copied": "📄 скопирован",
        "skipped": "⏭ пропущен",
        "failed": "❌ ошибка",
        "running": "⏳ выполняется",
        "partial": "⚠️ частично",
        "empty": "пусто",
    }.get(value, value or "—")


def _scan_action(value) -> str:
    return {
        "add": "добавление",
        "edit": "изменение",
        "convert": "конвертация",
        "skip": "пропуск",
        "failed": "ошибка",
    }.get(value, value or "—")


async def _render_scan_days(message: Message, page: int = 0,
                            edit: bool = False):
    total = count_scan_days()
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(int(page), pages - 1))
    rows = get_scan_days(PAGE_SIZE, page * PAGE_SIZE)

    html = (
        "<h3>🔎 История сканирований</h3>"
        f"<p>Дней: {total} · стр. {page + 1}/{pages}</p>"
    )
    kb_rows = []
    if not rows:
        html += "<p><i>Сканирований пока нет.</i></p>"
    else:
        html += _rich_table(
            ["Дата", "Сканов", "Файлов", "Добавлено", "Ошибок", "Период"],
            [
                [
                    r["day"],
                    r["runs"],
                    r["total"],
                    r["added"],
                    r["failed"],
                    f"{_local_dt(r['first_at'])[11:16]}–"
                    f"{_local_dt(r['last_at'])[11:16]}",
                ]
                for r in rows
            ],
            aligns=["left", "right", "right", "right", "right", "left"],
        )
        for r in rows:
            kb_rows.append([
                _btn(f"📅 {r['day']} · {r['runs']} скан. · {r['total']} файлов",
                     f"scan_day_{r['day']}_0")
            ])
        kb_rows.append(_scan_nav_row("scan_days", page, pages))

    kb_rows.append([
        _btn("⬅️ Статистика", "st_processed"),
        _btn("🔍 Поиск", "search"),
    ])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


async def _render_scan_day(message: Message, day: str, page: int = 0,
                           edit: bool = False):
    summary = get_scan_day_summary(day)
    if not summary:
        await _send_rich(
            message,
            f"<p>🔎 За <b>{_esc(day)}</b> сканирований нет.</p>",
        )
        return

    total = count_scan_files_for_day(day)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(int(page), pages - 1))
    files = get_scan_files_for_day(day, PAGE_SIZE, page * PAGE_SIZE)
    runs = count_scan_runs_for_day(day)

    html = (
        f"<h3>📅 Сканирования за {_esc(day)}</h3>"
        f"<p>Запусков: {runs} · файлов: {summary['total']} · "
        f"добавлено: {summary['added']} · изменено: {summary['changed']} · "
        f"пропущено: {summary['skipped']} · ошибок: {summary['failed']}</p>"
        f"<p>Период: {_local_dt(summary['first_at'])} — "
        f"{_local_dt(summary['last_at'])}</p>"
    )
    kb_rows = []
    if not files:
        html += "<p><i>Файлов за этот день нет.</i></p>"
    else:
        html += _rich_table(
            ["Скан", "Время", "Файл", "Действие", "Статус"],
            [
                [
                    r["run_id"],
                    _local_dt(r["started_at"])[11:19],
                    _cell(r["original_name"], 32),
                    _scan_action(r["action"]),
                    _scan_status(r["status"]),
                ]
                for r in files
            ],
            aligns=["right", "left", "left", "left", "left"],
        )
        html += f"<p>Стр. {page + 1}/{pages} · файлов: {total}</p>"
        kb_rows.append(_scan_nav_row(f"scanf_{day}", page, pages))

    kb_rows.append([
        _btn("⬅️ К дням", "scan_days_0"),
        _btn("⬅️ Статистика", "st_processed"),
    ])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


# ============================================================
# /start
# ============================================================
@router.message(Command("start"))
async def cmd_start(message: Message):
    _search_waiting.discard(message.chat.id)
    add_tg_user(message.chat.id)
    await message.answer(
        "👋 Бот работает <b>без Seafile</b> — только по локальной БД.\n\n"
        "Команды:\n"
        "• /stats — статистика\n"
        "• /scans — история сканирований\n"
        "• /sources — исходники\n"
        "• /search — поиск по имени файла\n"
        "• /reports — отчёты",
        parse_mode="HTML",
    )


# ============================================================
# /stats — вкладки
# ============================================================
@router.message(Command("stats"))
async def cmd_stats(message: Message):
    _search_waiting.discard(message.chat.id)
    await _render_stats(message, tab="processed")


@router.message(Command("scans"))
async def cmd_scans(message: Message):
    _search_waiting.discard(message.chat.id)
    await _render_scan_days(message)


@router.callback_query(F.data.startswith("st_"))
async def cb_stats_tab(cb: CallbackQuery):
    tab = cb.data.split("_", 1)[1]
    await _render_stats(cb.message, tab=tab, edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("fl_"))
async def cb_folder_list(cb: CallbackQuery):
    try:
        parts = cb.data.split("_", 3)
        if len(parts) < 3:
            raise ValueError
        _, short, page_s = parts[:3]
        tab = SHORT_TAB.get(short, "processed")
        page = int(page_s)
        sort_mode = parts[3] if len(parts) > 3 else None
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_stats(
        cb.message, tab=tab, edit=True, page=page, view="folders",
        sort_mode=sort_mode,
    )
    await cb.answer()


@router.callback_query(F.data.startswith("f_"))
async def cb_folder_select(cb: CallbackQuery):
    try:
        parts = cb.data.split("_", 3)
        if len(parts) < 3:
            raise ValueError
        _, short, idx_s = parts[:3]
        tab = SHORT_TAB.get(short, "processed")
        idx = int(idx_s)
        sort_mode = parts[3] if len(parts) > 3 else None
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_stats(
        cb.message, tab=tab, edit=True, folder_idx=idx, page=0,
        sort_mode=sort_mode,
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pg_"))
async def cb_page(cb: CallbackQuery):
    try:
        parts = cb.data.split("_", 4)
        if len(parts) < 4:
            raise ValueError
        _, short, idx_s, page_s = parts[:4]
        tab = SHORT_TAB.get(short, "processed")
        idx = int(idx_s)
        page = int(page_s)
        sort_mode = parts[4] if len(parts) > 4 else None
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_stats(
        cb.message, tab=tab, edit=True, folder_idx=idx, page=page,
        sort_mode=sort_mode,
    )
    await cb.answer()


@router.callback_query(F.data.startswith("sort_"))
async def cb_sort(cb: CallbackQuery):
    try:
        _, short, sort_mode, idx_s = cb.data.split("_", 3)
        tab = SHORT_TAB.get(short, "processed")
        idx = int(idx_s)
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_stats(
        cb.message, tab=tab, edit=True, folder_idx=idx, page=0,
        sort_mode=sort_mode,
    )
    await cb.answer()


@router.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("scan_days_"))
async def cb_scan_days(cb: CallbackQuery):
    try:
        page = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_scan_days(cb.message, page=page, edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("scan_day_"))
async def cb_scan_day(cb: CallbackQuery):
    try:
        _, _, day, page_s = cb.data.split("_", 3)
        page = int(page_s)
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_scan_day(cb.message, day, page=page, edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("scanf_"))
async def cb_scan_day_files(cb: CallbackQuery):
    try:
        _, day, page_s = cb.data.split("_", 2)
        page = int(page_s)
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_scan_day(cb.message, day, page=page, edit=True)
    await cb.answer()


@router.message(Command("search"))
async def cmd_search(message: Message):
    _search_waiting.discard(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        await _render_search(message, parts[1].strip())
    else:
        _search_waiting.add(message.chat.id)
        await message.answer(
            "🔍 Введите часть имени файла (например, <code>договор</code>):",
            parse_mode="HTML",
        )


@router.callback_query(F.data == "search")
async def cb_search(cb: CallbackQuery):
    _search_waiting.add(cb.message.chat.id)
    await cb.message.answer("🔍 Введите часть имени файла:")
    await cb.answer()


@router.callback_query(F.data.startswith("srch_"))
async def cb_search_page(cb: CallbackQuery):
    try:
        _, search_id, page_s = cb.data.split("_", 2)
        page = int(page_s)
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    query = _search_cache.get(search_id)
    if not query:
        await cb.answer("Поиск устарел, повторите /search", show_alert=True)
        return
    await _render_search(
        cb.message, query, page=page, edit=True, search_id=search_id
    )
    await cb.answer()


# ============================================================
# /sources — плоский список по папкам
# ============================================================
@router.message(Command("sources"))
async def cmd_sources(message: Message):
    _search_waiting.discard(message.chat.id)
    await _render_stats(message, tab="sources")


# ============================================================
# /reports
# ============================================================
@router.message(Command("reports"))
async def cmd_reports(message: Message):
    _search_waiting.discard(message.chat.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Периодический", callback_data="rep_periodic")],
        [InlineKeyboardButton(text="☀️ Утренний (вчера)", callback_data="rep_morning")],
        [InlineKeyboardButton(text="🌙 Вечерний (сегодня)", callback_data="rep_evening")],
    ])
    await message.answer("📈 Выберите отчёт:", reply_markup=kb)


@router.callback_query(F.data.startswith("rep_"))
async def cb_reports(cb: CallbackQuery):
    kind = cb.data.split("_", 1)[1]
    from reports import build_periodic_report_html, build_daily_report_html

    if kind == "periodic":
        html = build_periodic_report_html()
    elif kind == "morning":
        html = build_daily_report_html(is_morning=True)
    elif kind == "evening":
        html = build_daily_report_html(is_morning=False)
    else:
        html = "<p>Неизвестный отчёт.</p>"

    # Telegram HTML: урезаем (лимит 4096 символов)
    text = _html_to_telegram(html)[:3900] or "<i>Пусто.</i>"
    await cb.message.answer(text, parse_mode="HTML")
    await cb.answer()


def _html_to_telegram(html: str) -> str:
    """Грубое преобразование HTML таблиц в текст для Telegram."""
    import re
    # таблицы → плоский текст
    html = re.sub(r"</?table[^>]*>", "", html)
    html = re.sub(r"<tr[^>]*>", "\n", html)
    html = re.sub(r"<t[hd][^>]*>", " | ", html)
    html = re.sub(r"<h[1-6][^>]*>", "\n<b>", html)
    html = re.sub(r"</h[1-6]>", "</b>\n", html)
    html = re.sub(r"<p[^>]*>", "\n", html)
    html = re.sub(r"</p>", "", html)
    html = re.sub(r"<br\s*/?>", "\n", html)
    html = re.sub(r"<[^>]+>", "", html)  # остальное
    return html.strip()


# ============================================================
# dl_{id} — скачать PDF
# ============================================================
@router.callback_query(F.data.startswith("dl_"))
async def cb_download_pdf(cb: CallbackQuery):
    file_id = int(cb.data.split("_", 1)[1])
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM processed_files WHERE id = ?", (file_id,)
        ).fetchone()

    local = resolve_local_path(row["local_path"]) if row else None
    if not local or not local.exists():
        await cb.answer("❌ PDF не найден", show_alert=True)
        return

    await cb.answer("📤 Отправляю PDF...")
    try:
        await cb.message.answer_document(
            FSInputFile(local, filename=row["file_name"]),
            caption=f"📕 {row['file_name']}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# src_{id} — скачать исходник
# ============================================================
@router.callback_query(F.data.startswith("src_"))
async def cb_download_source(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    row = get_source_by_id(src_id)
    local = resolve_local_path(row["local_path"]) if row else None
    if not local or not local.exists():
        await cb.answer("❌ Исходник не найден", show_alert=True)
        return

    await cb.answer("📤 Отправляю исходник...")
    try:
        await cb.message.answer_document(
            FSInputFile(local, filename=row["original_name"]),
            caption=f"📄 v{row['version_num']} · {row['original_name']}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# spdf_{id} — скачать PDF по исходнику
# ============================================================
@router.callback_query(F.data.startswith("spdf_"))
async def cb_source_pdf(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    row = get_source_by_id(src_id)
    local = _pdf_for_source(row)
    if not local:
        await cb.answer("❌ PDF не найден", show_alert=True)
        return

    await cb.answer("📤 Отправляю PDF...")
    try:
        await cb.message.answer_document(
            FSInputFile(local, filename=local.name),
            caption=f"📕 {row['original_name']}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# ver_{id} — версии файла
# ============================================================
async def _show_versions(message: Message, src_id: int, page: int = 0,
                         edit: bool = False):
    row = get_source_by_id(src_id)
    if not row:
        return False

    with get_db() as conn:
        versions = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num DESC
        """, (row["path_in_seafile"],)).fetchall()

    items, page, pages = _paginate(versions, page, VERSION_PAGE_SIZE)
    table = _rich_table(
        ["ID", "Вер.", "Размер", "Создан"],
        [
            [
                v["id"],
                f"v{v['version_num']}",
                _human_size(v["file_size"]),
                _cell((v["created_at"] or "")[:16]),
            ]
            for v in items
        ],
        aligns=["right", "right", "right", "left"],
    )

    kb_rows = []
    if _pdf_for_source(row):
        kb_rows.append([_btn("📥 PDF", f"spdf_{src_id}")])
    for v in items:
        kb_rows.append([
            InlineKeyboardButton(
                text=f"📥 v{v['version_num']}",
                callback_data=f"src_{v['id']}",
            ),
            InlineKeyboardButton(
                text=f"📧 v{v['version_num']}",
                callback_data=f"mail_{v['id']}",
            ),
        ])
    kb_rows.append([
        InlineKeyboardButton(
            text="📧 Отправить все версии",
            callback_data=f"mailall_{src_id}",
        ),
    ])
    if pages > 1:
        kb_rows.append(_version_nav_row(src_id, page, pages))

    html = (
        f"<h3>📄 {_esc(row['original_name'])}</h3>"
        f"<p>📁 <code>{_esc(row['path_in_seafile'])}</code></p>"
        f"{table}"
        f"<p>Стр. {page + 1}/{pages} · версий: {len(versions)}</p>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)
    return True


@router.callback_query(F.data.startswith("ver_"))
async def cb_versions(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    if not await _show_versions(cb.message, src_id, page=0, edit=False):
        await cb.answer("❌ Файл не найден", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("vpg_"))
async def cb_versions_page(cb: CallbackQuery):
    try:
        _, src_id_s, page_s = cb.data.split("_", 2)
        src_id = int(src_id_s)
        page = int(page_s)
    except (ValueError, AttributeError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    if not await _show_versions(cb.message, src_id, page=page, edit=True):
        await cb.answer("❌ Файл не найден", show_alert=True)
        return
    await cb.answer()


# ============================================================
# mail_{id} — отправить версию (исходник + PDF)
# ============================================================
@router.callback_query(F.data.startswith("mail_"))
async def cb_mail_version(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    row = get_source_by_id(src_id)
    if not row:
        await cb.answer("❌ Версия не найдена", show_alert=True)
        return

    await cb.answer("📧 Отправляю...")
    ok = send_source_version(row)
    if ok:
        await cb.message.answer(
            f"✅ Отправлено на {settings.email_to or '(EMAIL_TO не задан)'}"
        )
    else:
        await cb.message.answer("❌ Ошибка отправки (см. лог)")


# ============================================================
# mailp_{id} — отправить processed (PDF + исходник)
# ============================================================
@router.callback_query(F.data.startswith("mailp_"))
async def cb_mail_processed(cb: CallbackQuery):
    file_id = int(cb.data.split("_", 1)[1])
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM processed_files WHERE id = ?", (file_id,)
        ).fetchone()

    if not row:
        await cb.answer("❌ Запись не найдена", show_alert=True)
        return

    await cb.answer("📧 Отправляю...")
    ok = send_processed_file(row)
    if ok:
        await cb.message.answer(
            f"✅ Отправлено на {settings.email_to or '(EMAIL_TO не задан)'}"
        )
    else:
        await cb.message.answer("❌ Ошибка отправки (см. лог)")


# ============================================================
# mailall_{id} — все версии на email
# ============================================================
@router.callback_query(F.data.startswith("mailall_"))
async def cb_mail_all(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    row = get_source_by_id(src_id)
    if not row:
        await cb.answer("❌ Файл не найден", show_alert=True)
        return

    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num ASC
        """, (row["path_in_seafile"],)).fetchall()

    await cb.answer(f"📧 Отправляю {len(rows)} версий...")

    sent = 0
    for r in rows:
        if send_source_version(r):
            sent += 1

    if sent == len(rows):
        await cb.message.answer(f"✅ Отправлено {sent}/{len(rows)} версий")
    else:
        await cb.message.answer(f"⚠️ Отправлено {sent}/{len(rows)} (см. лог)")


@router.message(F.text)
async def handle_search_text(message: Message):
    chat_id = message.chat.id
    if chat_id not in _search_waiting:
        return
    _search_waiting.discard(chat_id)
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        await message.answer("Поиск отменён.")
        return
    await _render_search(message, text)
