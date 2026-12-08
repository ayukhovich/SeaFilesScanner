"""
Telegram-бот, работающий только через REST core.

Команды:
    /start    -- регистрация chat_id
    /stats    -- изменённые / за день / удалённые / исходники (по папкам)
    /sources  -- версии исходников по папкам
    /search   -- поиск по имени файла
    /reports  -- периодический / утренний / вечерний отчёт
    /settings -- настройки бота и рассылок (кнопки)
    /setlimit, /setinterval, /setmorning, /setevening, /setemail -- команды

Данные, файлы, письма и отчёты всегда запрашиваются у REST core.
"""
import logging
import posixpath
import re
import secrets
import time
from html import escape

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile, InputRichMessage,
)

from bot.event_log import log_event
from clients.rest_client import RESTClient, RESTError
from settings import settings

logger = logging.getLogger(__name__)
router = Router()
client = RESTClient()

TAB_LABELS = {
    "processed": "📥 Изменённые",
    "recent": "🕐 За последний день",
    "deleted": "🗑 Удалённые",
    "sources": "📂 Исходники",
}
TAB_SHORT = {"processed": "p", "recent": "r", "deleted": "d", "sources": "s"}
SHORT_TAB = {v: k for k, v in TAB_SHORT.items()}
DEFAULT_PAGE_SIZE = 10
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
_settings_waiting: dict[int, str] = {}

# Логические ключи настроек, которые меняются из бота.
BOT_SETTING_PROMPTS = {
    "page": "📋 Введите число строк в таблице документов (1–100):",
    "interval": "⏱ Введите интервал периодического отчёта в минутах (1–1440):",
    "morning": "☀️ Введите время утреннего отчёта в формате <code>HH:MM</code>:",
    "evening": "🌙 Введите время вечернего отчёта в формате <code>HH:MM</code>:",
    "email": "📧 Введите <code>on</code> / <code>off</code> для email-рассылки:",
    "email_interval": "⏱ Введите интервал email в часах (1–24), он применится к будням и выходным:",
    "email_blank": "📭 Введите <code>on</code> / <code>off</code> для писем без изменений:",
    "email_attach": "📎 Введите <code>on</code> / <code>off</code> для вложений PDF:",
}

# Команды, дублирующие кнопки на экране настроек.
BOT_SETTING_COMMANDS = {
    "setlimit": "page",
    "setinterval": "interval",
    "setmorning": "morning",
    "setevening": "evening",
    "setemail": "email",
    "setemailinterval": "email_interval",
    "setemailblank": "email_blank",
    "setemailattach": "email_attach",
}

_settings_cache: dict = {}
_settings_cached_at: float = 0.0


# ============================================================
# Утилиты
# ============================================================
def _local_dt(value) -> str:
    """Обрезает ISO-дату REST до читаемого локального вида."""
    if not value:
        return "—"
    return str(value)[:19].replace("T", " ")


def _human_size(size) -> str:
    """Форматирует байты в B/KB/MB/GB/TB."""
    if not size:
        return "0 B"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _folder_of(path_in_seafile: str | None) -> str:
    """Возвращает POSIX-каталог файла (корень — "/")."""
    if not path_in_seafile:
        return "/"
    folder = posixpath.dirname(str(path_in_seafile).replace("\\", "/"))
    return "/" if folder in (".", "") else folder


def _short(text, limit: int = 40) -> str:
    """Обрезает текст с многоточием для кнопок и таблиц."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _esc(value) -> str:
    """Экранирует HTML в данных, пришедших из REST."""
    return escape(str(value or ""), quote=False)


def _btn(text: str, callback_data: str) -> InlineKeyboardButton:
    """Короткий конструктор inline-кнопки."""
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def _cell(value, limit: int | None = None) -> str:
    """Готовит значение для ячейки rich-таблицы Telegram."""
    text = _short(value, limit) if limit else str(value or "")
    return text.replace("\r", " ").replace("\n", " ")


def _rich_table(headers, rows, aligns=None) -> str:
    """Собирает HTML-таблицу для InputRichMessage."""
    parts = ["<table bordered striped compact><thead><tr>"]
    parts.extend(f"<th>{_esc(h)}</th>" for h in headers)
    parts.append("</tr></thead><tbody>")
    for row in rows:
        cells = []
        for i, value in enumerate(row):
            align = ""
            if aligns and i < len(aligns) and aligns[i]:
                align = f' align="{aligns[i]}"'
            cells.append(f"<td{align}>{_esc(value)}</td>")
        parts.append("<tr>" + "".join(cells) + "</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def _rich(html: str) -> InputRichMessage:
    """Оборачивает HTML в объект rich-сообщения aiogram."""
    return InputRichMessage(html=html)


def _clear_waiting(chat_id: int) -> None:
    """Сбрасывает режим ожидания поиска и ввода настройки."""
    _search_waiting.discard(chat_id)
    _settings_waiting.pop(chat_id, None)


def _runtime_settings() -> dict:
    """Возвращает рабочие настройки REST с коротким кэшем."""
    global _settings_cached_at
    now = time.monotonic()
    if _settings_cache and now - _settings_cached_at < 30:
        return dict(_settings_cache)
    try:
        values = client.app_settings()
        _settings_cache.clear()
        _settings_cache.update(values)
        _settings_cached_at = now
    except RESTError as exc:
        logger.warning("Не удалось прочитать настройки: %s", exc.message)
    return dict(_settings_cache)


def _invalidate_settings() -> None:
    """Сбрасывает кэш настроек после сохранения."""
    global _settings_cached_at
    _settings_cache.clear()
    _settings_cached_at = 0.0


def _page_size() -> int:
    """Возвращает количество строк в таблицах бота из REST."""
    try:
        size = int(_runtime_settings().get("bot_table_page_size", DEFAULT_PAGE_SIZE))
    except (TypeError, ValueError):
        return DEFAULT_PAGE_SIZE
    return size if 1 <= size <= 100 else DEFAULT_PAGE_SIZE


def _hhmm(hour, minute) -> str:
    """Форматирует время из настроек как HH:MM."""
    try:
        return f"{int(hour):02d}:{int(minute):02d}"
    except (TypeError, ValueError):
        return "—"


def _global_nav_row() -> list:
    """Единая строка навигации внизу каждого экрана."""
    return [
        _btn("📊 Статистика", "st_processed"),
        _btn("🔎 Сканы", "scan_days_0"),
        _btn("📈 Отчёты", "reports_open"),
        _btn("⚙️ Настройки", "cfg_open"),
    ]


async def _send_rich(message: Message, html: str, kb=None):
    """Отправляет новое rich-сообщение в текущий чат."""
    await message.bot.send_rich_message(
        chat_id=message.chat.id,
        rich_message=_rich(html),
        reply_markup=kb,
    )


async def _edit_rich(message: Message, html: str, kb=None):
    """Редактирует сообщение, а при ошибке отправляет новое."""
    try:
        await message.edit_text(rich_message=_rich(html), reply_markup=kb)
    except Exception:
        await _send_rich(message, html, kb)


def _remember_search(query: str) -> str:
    """Кэширует поисковый запрос под коротким id для callback-кнопок."""
    search_id = secrets.token_hex(5)
    _search_cache[search_id] = query
    if len(_search_cache) > 200:
        _search_cache.pop(next(iter(_search_cache)))
    return search_id


def _paginate(items, page: int, page_size: int):
    """Возвращает срез страницы, её номер и общее число страниц."""
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    start = page * page_size
    return items[start:start + page_size], page, pages


def _filter_rows(rows, folder: str | None):
    """Оставляет файлы выбранной папки, включая вложенные."""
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
    """Для исходников удобнее имя, для остальных вкладок — дата."""
    return "name" if tab == "sources" else "date"


def _sort_rows(rows, tab: str, mode: str):
    """Сортирует плоские строки под выбранный режим."""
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
    """Сортирует группы версий по первой (самой новой) версии."""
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
    """Заголовок вкладки с выбранной папкой."""
    title = TAB_LABELS[tab]
    if folder:
        title += f" · 📁 {_short(folder, 55)}"
        if any(_folder_of(r["path_in_seafile"]) != folder for r in rows):
            title += " (включая подпапки)"
    return title


def _pdf_for_source(source_row) -> bool:
    """Проверяет наличие PDF через REST, не ломая рендер при сбое."""
    if not source_row:
        return False
    try:
        return client.source_pdf_exists(int(source_row["id"]))
    except RESTError:
        return False


def _header(counts: dict[str, int], folders_total: int) -> str:
    """Общая шапка статистики для всех экранов."""
    return (
        "<blockquote>📊 <b>Статистика</b><br>"
        f"Папок: {folders_total} · изменено: {counts['processed']} · "
        f"за день: {counts['recent']} · удалено: {counts['deleted']} · "
        f"исходников: {counts['sources']} · сканирований: {counts['scans']}"
        "</blockquote>"
    )


def _tab_keyboard(tab: str, counts: dict[str, int]):
    """Кнопки переключения вкладок с текущими счётчиками."""
    def label(key: str) -> str:
        """Текст кнопки вкладки с отметкой активной."""
        mark = "✅ " if tab == key else ""
        return f"{mark}{TAB_LABELS[key]} ({counts[key]})"

    return [
        [_btn(label("processed"), "st_processed"), _btn(label("recent"), "st_recent")],
        [_btn(label("deleted"), "st_deleted"), _btn(label("sources"), "st_sources")],
        [_btn("🔎 Сканирования", "scan_days_0")],
    ]


def _nav_row(short: str, folder_idx: int, page: int, pages: int, sort_mode: str):
    """Строка пагинации для списка файлов."""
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
    """Строка пагинации списка папок."""
    row = []
    if page > 0:
        row.append(_btn("◀️", f"fl_{short}_{page - 1}_{sort_mode}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(_btn("▶️", f"fl_{short}_{page + 1}_{sort_mode}"))
    return row


def _version_nav_row(src_id: int, page: int, pages: int):
    """Строка пагинации версий одного исходника."""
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
    """Строит экран со списком папок и кнопками перехода к файлам."""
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
    kb_rows.append(_global_nav_row())
    return text, kb_rows


def _render_processed_files(tab: str, rows, folder, folder_idx: int, page: int,
                            counts, folders_total: int, sort_mode: str):
    """Таблица изменённых/недавних файлов и действия с ними."""
    short = TAB_SHORT[tab]
    rows = _sort_rows(rows, tab, sort_mode)
    items, page, pages = _paginate(rows, page, _page_size())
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
    kb_rows.append(_global_nav_row())
    return text, kb_rows


def _render_deleted_files(tab: str, rows, folder, folder_idx: int, page: int,
                          counts, folders_total: int, sort_mode: str):
    """Таблица удалённых файлов."""
    short = TAB_SHORT[tab]
    rows = _sort_rows(rows, tab, sort_mode)
    items, page, pages = _paginate(rows, page, _page_size())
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
    kb_rows.append(_global_nav_row())
    return text, kb_rows


def _render_source_files(tab: str, rows, folder, folder_idx: int, page: int,
                         counts, folders_total: int, sort_mode: str):
    """Таблица исходников; версии одного пути показываются одной строкой."""
    short = TAB_SHORT[tab]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["path_in_seafile"], []).append(r)
    files = _sort_source_files(list(groups.values()), sort_mode)

    items, page, pages = _paginate(files, page, _page_size())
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
    kb_rows.append(_global_nav_row())
    return text, kb_rows


def _render_files(tab: str, rows, folder, folder_idx: int, page: int,
                  counts, folders_total: int, sort_mode: str):
    """Диспетчер рендера по типу вкладки."""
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
    """Загружает /api/stats и рисует нужный экран статистики."""
    if tab not in TAB_LABELS:
        tab = "processed"
    modes = SORT_MODES[tab]
    if sort_mode not in modes:
        sort_mode = _default_sort(tab)

    try:
        data = client.stats(tab)
    except RESTError as exc:
        await message.answer(f"REST error: {exc.message}")
        return

    counts = data["counts"]
    folders_total = data["folders_total"]
    folder_counts = [(item["folder"], item["count"]) for item in data["folders"]]
    # REST отдаёт исходники группами; для фильтрации разворачиваем версии.
    if tab == "sources":
        rows = [
            version
            for item in data["items"]
            for version in item.get("versions", [])
        ]
    else:
        rows = data["items"]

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


async def _render_search(message: Message, query: str, page: int = 0,
                         edit: bool = False, search_id: str | None = None):
    """Ищет одновременно обработанные файлы и исходники, показывает обе группы."""
    query = (query or "").strip()
    if not query:
        await message.answer("🔍 Введите часть имени файла.")
        return

    try:
        # Сначала дешёвые запросы limit=1, чтобы узнать общее число страниц.
        p_head = client.search(query, "processed", limit=1, offset=0)
        s_head = client.search(query, "sources", limit=1, offset=0)
        p_total = p_head["total"]
        s_total = s_head["total"]
        pages = max(
            1,
            (p_total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE,
            (s_total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE,
        )
        page = max(0, min(int(page), pages - 1))
        offset = page * SEARCH_PAGE_SIZE
        processed = client.search(
            query, "processed", SEARCH_PAGE_SIZE, offset
        )["items"]
        source_files = [
            item["versions"]
            for item in client.search(
                query, "sources", SEARCH_PAGE_SIZE, offset
            )["items"]
        ]
    except RESTError as exc:
        await message.answer(f"REST error: {exc.message}")
        return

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
    """Пагинация истории сканирований."""
    row = []
    if page > 0:
        row.append(_btn("⬅️ Назад", f"{prefix}_{page - 1}"))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(_btn("Посмотреть далее ➡️", f"{prefix}_{page + 1}"))
    return row


def _scan_status(value) -> str:
    """Человекочитаемый статус файла сканирования."""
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
    """Человекочитаемое действие над файлом."""
    return {
        "add": "добавление",
        "edit": "изменение",
        "convert": "конвертация",
        "skip": "пропуск",
        "failed": "ошибка",
    }.get(value, value or "—")


async def _render_scan_days(message: Message, page: int = 0,
                            edit: bool = False):
    """Список дней с историей сканирований."""
    try:
        size = _page_size()
        data = client.scan_days(size, 0)
    except RESTError as exc:
        await message.answer(f"REST error: {exc.message}")
        return
    total = data["total"]
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(int(page), pages - 1))
    if page:
        try:
            rows = client.scan_days(size, page * size)["items"]
        except RESTError as exc:
            await message.answer(f"REST error: {exc.message}")
            return
    else:
        rows = data["items"]

    html = (
        "<h3>🔎 История сканирований</h3>"
        f"<p>Дней: {total} · стр. {page + 1}/{pages}</p>"
    )
    kb_rows = []
    if not rows:
        html += "<p><i>Сканирований пока нет.</i></p>"
    else:
        html += _rich_table(
            ["Дата", "Сканов", "Файлов", "Новых", "Ошибок", "Период"],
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
    kb_rows.append(_global_nav_row())
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


async def _render_scan_day(message: Message, day: str, page: int = 0,
                           edit: bool = False):
    """Сводка и файлы одного дня сканирования."""
    size = _page_size()
    try:
        data = client.scan_day(day, file_limit=size, file_offset=0)
    except RESTError as exc:
        if exc.status == 404:
            await _send_rich(
                message,
                f"<p>🔎 За <b>{_esc(day)}</b> сканирований нет.</p>",
            )
        else:
            await message.answer(f"REST error: {exc.message}")
        return

    summary = data["summary"]
    total = data["files"]["total"]
    runs = summary.get("runs", 0)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(int(page), pages - 1))
    if page:
        try:
            files = client.scan_day(
                day, file_limit=size, file_offset=page * size
            )["files"]["items"]
        except RESTError as exc:
            await message.answer(f"REST error: {exc.message}")
            return
    else:
        files = data["files"]["items"]

    html = (
        f"<h3>📅 Сканирования за {_esc(day)}</h3>"
        f"<p>Запусков: {runs} · файлов: {summary['total']} · "
        f"новых: {summary['added']} · новых версий: {summary['changed']} · "
        f"переконвертировано: {summary.get('converted', 0)} · "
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
    kb_rows.append(_global_nav_row())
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
    """Регистрирует чат для отчётов и показывает список команд."""
    _clear_waiting(message.chat.id)
    try:
        client.add_tg_user(message.chat.id)
        log_event(
            "start",
            chat_id=message.chat.id,
            details="Чат зарегистрирован для отчётов",
        )
    except RESTError as exc:
        logger.warning("Could not register chat_id: %s", exc.message)
        log_event("start", status="error", chat_id=message.chat.id, error=exc.message)
    html = (
        "<h2>👋 Seafile-бот</h2>"
        "<blockquote>Работает через REST-ядро: файлы, письма и отчёты "
        "запрашиваются у единого сервера.</blockquote>"
        "<h3>Основные команды</h3>"
        + _rich_table(
            ["Команда", "Что делает"],
            [
                ["/stats", "изменённые, удалённые и исходники"],
                ["/scans", "история сканирований по дням"],
                ["/sources", "версии исходников"],
                ["/search", "поиск по имени файла"],
                ["/reports", "периодический и ежедневные отчёты"],
                ["/settings", "настройки бота кнопками"],
                ["/setlimit · /setinterval", "число строк и интервал отчёта"],
                ["/setmorning · /setevening", "время утреннего и вечернего отчёта"],
                ["/setemail", "включить / выключить email"],
                ["/setemailinterval · /setemailblank", "интервал и письма без изменений"],
                ["/setemailattach", "вложения PDF в письмах"],
            ],
        )
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            _btn("📊 Статистика", "st_processed"),
            _btn("🔎 Сканирования", "scan_days_0"),
        ],
        [
            _btn("📈 Отчёты", "reports_open"),
            _btn("⚙️ Настройки", "cfg_open"),
        ],
    ])
    await _send_rich(message, html, kb)


# ============================================================
# /stats — вкладки
# ============================================================
@router.message(Command("stats"))
async def cmd_stats(message: Message):
    """Открывает вкладку изменённых файлов."""
    _clear_waiting(message.chat.id)
    log_event("cmd_stats", chat_id=message.chat.id)
    await _render_stats(message, tab="processed")


@router.message(Command("scans"))
async def cmd_scans(message: Message):
    """Открывает историю сканирований."""
    _clear_waiting(message.chat.id)
    log_event("cmd_scans", chat_id=message.chat.id)
    await _render_scan_days(message)


@router.callback_query(F.data.startswith("st_"))
async def cb_stats_tab(cb: CallbackQuery):
    """Переключение вкладки статистики."""
    tab = cb.data.split("_", 1)[1]
    await _render_stats(cb.message, tab=tab, edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("fl_"))
async def cb_folder_list(cb: CallbackQuery):
    """Показывает список папок выбранной вкладки."""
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
    """Открывает файлы выбранной папки."""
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
    """Пагинация файлов внутри вкладки/папки."""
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
    """Циклически меняет режим сортировки."""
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
    """Кнопка-счётчик страницы: только гасит индикатор Telegram."""
    await cb.answer()


@router.callback_query(F.data.startswith("scan_days_"))
async def cb_scan_days(cb: CallbackQuery):
    """Пагинация списка дней сканирований."""
    try:
        page = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        await cb.answer("Некорректная кнопка", show_alert=True)
        return
    await _render_scan_days(cb.message, page=page, edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("scan_day_"))
async def cb_scan_day(cb: CallbackQuery):
    """Открывает детали выбранного дня."""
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
    """Пагинация файлов внутри дня сканирования."""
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
    """Ищет сразу или переводит чат в режим ожидания запроса."""
    _clear_waiting(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        query = parts[1].strip()
        log_event("search", chat_id=message.chat.id, details=query)
        await _render_search(message, query)
    else:
        log_event("search", chat_id=message.chat.id, details="Ожидание запроса")
        _search_waiting.add(message.chat.id)
        await message.answer(
            "🔍 Введите часть имени файла (например, <code>договор</code>):",
            parse_mode="HTML",
        )


@router.callback_query(F.data == "search")
async def cb_search(cb: CallbackQuery):
    """Кнопка поиска: просит пользователя ввести запрос."""
    _clear_waiting(cb.message.chat.id)
    _search_waiting.add(cb.message.chat.id)
    await cb.message.answer("🔍 Введите часть имени файла:")
    await cb.answer()


@router.callback_query(F.data.startswith("srch_"))
async def cb_search_page(cb: CallbackQuery):
    """Пагинация результатов поиска по сохранённому id запроса."""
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
    """Открывает вкладку исходников."""
    _clear_waiting(message.chat.id)
    log_event("cmd_sources", chat_id=message.chat.id)
    await _render_stats(message, tab="sources")


# ============================================================
# /reports
# ============================================================
REPORT_TITLES = {
    "periodic": "🔄 Периодический отчёт",
    "morning": "☀️ Утренний отчёт · вчера",
    "evening": "🌙 Вечерний отчёт · сегодня",
}


def _rich_report(raw_html: str, title: str) -> str:
    """Преобразует HTML отчёта REST в rich-сообщение Telegram."""
    text = re.sub(r"<table[^>]*>", "<table bordered striped compact>", raw_html or "")
    text = re.sub(r"\s+class=['\"][^'\"]*['\"]", "", text)
    rich = (
        f"<h2>{_esc(title)}</h2>"
        "<blockquote>Сводка подготовлена REST-ядром</blockquote>"
        f"{text}"
    )
    if len(rich) > 3800:
        rich = rich[:3800]
        for tag in ("p", "tr", "thead", "tbody", "table"):
            if f"<{tag}" in rich and f"</{tag}>" not in rich:
                rich += f"</{tag}>"
        rich += "<p><i>… показано только начало отчёта</i></p>"
    return rich


async def _render_reports_menu(message: Message):
    """Красивое меню выбора отчёта."""
    html = (
        "<h2>📈 Отчёты</h2>"
        "<blockquote>Выберите период — ответ придёт rich-таблицей "
        "с кнопками перехода.</blockquote>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            _btn("🔄 Периодический", "rep_periodic"),
            _btn("☀️ Утренний", "rep_morning"),
        ],
        [_btn("🌙 Вечерний", "rep_evening")],
        _global_nav_row(),
    ])
    await _send_rich(message, html, kb)


@router.message(Command("reports"))
async def cmd_reports(message: Message):
    """Показывает кнопки выбора отчёта."""
    _clear_waiting(message.chat.id)
    log_event("cmd_reports", chat_id=message.chat.id)
    await _render_reports_menu(message)


@router.callback_query(F.data == "reports_open")
async def cb_reports_open(cb: CallbackQuery):
    """Открывает меню отчётов из глобальной навигации."""
    await _render_reports_menu(cb.message)
    await cb.answer()


@router.callback_query(F.data.startswith("rep_"))
async def cb_reports(cb: CallbackQuery):
    """Запрашивает HTML отчёта и отправляет его rich-сообщением."""
    kind = cb.data.split("_", 1)[1]
    try:
        if kind == "periodic":
            html = client.report_periodic()
        elif kind == "morning":
            html = client.report_morning()
        elif kind == "evening":
            html = client.report_evening()
        else:
            html = "<p>Неизвестный отчёт.</p>"
    except RESTError as exc:
        log_event(
            "report_request", status="error", chat_id=cb.message.chat.id,
            details=f"rep_{kind}", error=exc.message,
        )
        await cb.answer(f"REST error: {exc.message}", show_alert=True)
        return

    log_event("report_request", chat_id=cb.message.chat.id, details=f"rep_{kind}")
    title = REPORT_TITLES.get(kind, "📈 Отчёт")
    await _send_rich(
        cb.message,
        _rich_report(html, title),
        InlineKeyboardMarkup(inline_keyboard=[_global_nav_row()]),
    )
    await cb.answer()


# ============================================================
# /settings — настройки бота кнопками и командами
# ============================================================
SETTING_TITLES = {
    "page": "📋 Число строк таблицы",
    "interval": "⏱ Интервал отчёта",
    "morning": "☀️ Утренний отчёт",
    "evening": "🌙 Вечерний отчёт",
    "email": "📧 Email-рассылка",
    "email_interval": "⏱ Интервал email",
    "email_blank": "📭 Письма без изменений",
    "email_attach": "📎 Вложения PDF",
}


def _yes_no(value) -> str:
    """Короткое человекочитаемое представление флага."""
    return "вкл" if value else "выкл"


def _as_int(value, fallback: int) -> int:
    """Безопасно приводит значение настройки к int."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


async def _render_settings(message: Message, edit: bool = False):
    """Показывает текущие настройки бота и рассылок."""
    values = _runtime_settings()
    rows = [
        ["📋 Строк в таблице", _as_int(values.get("bot_table_page_size"), DEFAULT_PAGE_SIZE)],
        ["⏱ Периодический отчёт", f"{_as_int(values.get('bot_report_interval_minutes'), 10)} мин"],
        [
            "☀️ Утренний отчёт",
            _hhmm(values.get("bot_morning_report_hour"), values.get("bot_morning_report_minute")),
        ],
        [
            "🌙 Вечерний отчёт",
            _hhmm(values.get("bot_evening_report_hour"), values.get("bot_evening_report_minute")),
        ],
        ["📧 Email по расписанию", _yes_no(values.get("hourly_email_enabled"))],
        [
            "📧 Интервал email",
            f"{_as_int(values.get('hourly_email_weekday_interval_hours'), 1)} ч (будни) / "
            f"{_as_int(values.get('hourly_email_weekend_interval_hours'), 1)} ч (выходные)",
        ],
        ["📧 Письма без изменений", _yes_no(values.get("hourly_email_send_if_no_changes"))],
        ["📧 Вложения PDF", _yes_no(values.get("hourly_email_attach_documents"))],
    ]
    html = (
        "<h2>⚙️ Настройки бота</h2>"
        "<blockquote>Изменения сохраняются в REST и подхватываются "
        "без перезапуска бота.</blockquote>"
        + _rich_table(["Параметр", "Значение"], rows, aligns=["left", "right"])
    )
    kb_rows = [
        [_btn("📋 Строки таблицы", "cfg_page"), _btn("⏱ Интервал", "cfg_interval")],
        [_btn("☀️ Утро", "cfg_morning"), _btn("🌙 Вечер", "cfg_evening")],
        [_btn("📧 Email", "cfg_email"), _btn("🔄 Вкл/Выкл email", "cfg_email_toggle")],
        [_btn("⏱ Email интервал", "cfg_email_interval"), _btn("📭 Без изменений", "cfg_email_blank")],
        [_btn("📎 Вложения PDF", "cfg_email_attach")],
        [_btn("📕 Команды", "cfg_help")],
        _global_nav_row(),
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


async def _render_settings_help(message: Message, edit: bool = False):
    """Показывает список команд настройки и примеры значений."""
    html = (
        "<h2>📕 Команды настройки</h2>"
        "<blockquote>Можно менять настройки кнопками выше или командами "
        "с аргументом.</blockquote>"
        + _rich_table(
            ["Команда", "Пример", "Что задаёт"],
            [
                ["/setlimit", "/setlimit 25", "строк в таблице документов"],
                ["/setinterval", "/setinterval 30", "интервал отчёта, минут"],
                ["/setmorning", "/setmorning 08:30", "время утреннего отчёта"],
                ["/setevening", "/setevening 19:00", "время вечернего отчёта"],
                ["/setemail", "/setemail on", "email-рассылка (on/off)"],
                ["/setemailinterval", "/setemailinterval 2", "интервал email, часов"],
                ["/setemailblank", "/setemailblank on", "письма без изменений"],
                ["/setemailattach", "/setemailattach on", "вложения PDF"],
            ],
            aligns=["left", "left", "left"],
        )
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [_btn("⬅️ К настройкам", "cfg_open")],
        _global_nav_row(),
    ])
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)


async def _prompt_setting(message: Message, key: str):
    """Просит пользователя ввести значение выбранной настройки."""
    title = SETTING_TITLES.get(key, "Настройка")
    prompt = BOT_SETTING_PROMPTS.get(key, "Введите значение:")
    html = (
        f"<h3>✏️ {_esc(title)}</h3>"
        f"<p>{prompt}</p>"
        "<p><i>Отмена — кнопка ниже или любая другая команда.</i></p>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [_btn("❌ Отмена", "cfg_open")],
        _global_nav_row(),
    ])
    await _send_rich(message, html, kb)


def _parse_bool(text: str):
    """Понимает основные способы написать да/нет."""
    value = (text or "").strip().lower()
    if value in ("on", "true", "1", "yes", "вкл", "да"):
        return True
    if value in ("off", "false", "0", "no", "выкл", "нет"):
        return False
    return None


async def _save_values(message: Message, payload: dict, action: str,
                       details: str) -> bool:
    """Отправляет выбранные настройки в REST и пишет событие в журнал."""
    try:
        client.update_app_settings(payload)
    except RESTError as exc:
        await message.answer(f"❌ Не удалось сохранить: {exc.message}")
        log_event(action, status="error", chat_id=message.chat.id,
                  details=details, error=exc.message)
        return False
    _invalidate_settings()
    log_event(action, chat_id=message.chat.id, details=details)
    return True


async def _apply_settings_value(message: Message, key: str, raw: str,
                                action: str = "cmd_settings") -> bool:
    """Проверяет ввод и сохраняет настройку через REST."""
    text = (raw or "").strip()
    if key == "page":
        if not text.isdigit() or not 1 <= int(text) <= 100:
            await message.answer("❌ Введите целое число от 1 до 100.")
            return False
        payload = {"bot_table_page_size": int(text)}
        details = f"bot_table_page_size={text}"
    elif key == "interval":
        if not text.isdigit() or not 1 <= int(text) <= 1440:
            await message.answer("❌ Введите целое число от 1 до 1440.")
            return False
        payload = {"bot_report_interval_minutes": int(text)}
        details = f"bot_report_interval_minutes={text}"
    elif key in ("morning", "evening"):
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
        if not match:
            await message.answer("❌ Нужен формат HH:MM, например 08:30.")
            return False
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            await message.answer("❌ Час 0–23, минуты 0–59.")
            return False
        payload = {
            f"bot_{key}_report_hour": hour,
            f"bot_{key}_report_minute": minute,
        }
        details = f"bot_{key}_report={hour:02d}:{minute:02d}"
    elif key == "email":
        enabled = _parse_bool(text)
        if enabled is None:
            await message.answer("❌ Введите on или off.")
            return False
        payload = {"hourly_email_enabled": enabled}
        details = f"hourly_email_enabled={enabled}"
    elif key == "email_interval":
        if not text.isdigit() or not 1 <= int(text) <= 24:
            await message.answer("❌ Введите целое число от 1 до 24.")
            return False
        payload = {
            "hourly_email_weekday_interval_hours": int(text),
            "hourly_email_weekend_interval_hours": int(text),
        }
        details = f"hourly_email_interval_hours={text}"
    elif key in ("email_blank", "email_attach"):
        enabled = _parse_bool(text)
        if enabled is None:
            await message.answer("❌ Введите on или off.")
            return False
        field = (
            "hourly_email_send_if_no_changes"
            if key == "email_blank"
            else "hourly_email_attach_documents"
        )
        payload = {field: enabled}
        details = f"{field}={enabled}"
    else:
        await message.answer("❌ Неизвестная настройка.")
        return False

    return await _save_values(message, payload, action, details)


async def _command_value(message: Message, key: str, action: str):
    """Обрабатывает команду /set* с аргументом или без него."""
    _clear_waiting(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        if await _apply_settings_value(message, key, parts[1].strip(), action):
            await _render_settings(message)
    else:
        log_event(action, chat_id=message.chat.id, details="Ожидание значения")
        _settings_waiting[message.chat.id] = key
        await _prompt_setting(message, key)


@router.message(Command("settings"))
async def cmd_settings(message: Message):
    """Показывает настройки бота."""
    _clear_waiting(message.chat.id)
    log_event("cmd_settings", chat_id=message.chat.id)
    await _render_settings(message)


@router.message(Command("setlimit"))
async def cmd_setlimit(message: Message):
    """Задаёт число строк таблицы документов."""
    await _command_value(message, "page", "cmd_setlimit")


@router.message(Command("setinterval"))
async def cmd_setinterval(message: Message):
    """Задаёт интервал периодического отчёта."""
    await _command_value(message, "interval", "cmd_setinterval")


@router.message(Command("setmorning"))
async def cmd_setmorning(message: Message):
    """Задаёт время утреннего отчёта."""
    await _command_value(message, "morning", "cmd_setmorning")


@router.message(Command("setevening"))
async def cmd_setevening(message: Message):
    """Задаёт время вечернего отчёта."""
    await _command_value(message, "evening", "cmd_setevening")


@router.message(Command("setemail"))
async def cmd_setemail(message: Message):
    """Включает или выключает email-рассылку."""
    await _command_value(message, "email", "cmd_setemail")


@router.message(Command("setemailinterval"))
async def cmd_setemailinterval(message: Message):
    """Задаёт интервал email для будней и выходных."""
    await _command_value(message, "email_interval", "cmd_setemailinterval")


@router.message(Command("setemailblank"))
async def cmd_setemailblank(message: Message):
    """Управляет письмами без изменений."""
    await _command_value(message, "email_blank", "cmd_setemailblank")


@router.message(Command("setemailattach"))
async def cmd_setemailattach(message: Message):
    """Управляет вложениями PDF в письмах."""
    await _command_value(message, "email_attach", "cmd_setemailattach")


@router.callback_query(F.data.startswith("cfg_"))
async def cb_settings(cb: CallbackQuery):
    """Обрабатывает кнопки экрана настроек."""
    action = cb.data.split("_", 1)[1]
    chat_id = cb.message.chat.id if cb.message else None

    if action == "open":
        _clear_waiting(chat_id)
        log_event("cmd_settings", chat_id=chat_id, details="Экран настроек")
        await _render_settings(cb.message, edit=True)
    elif action == "help":
        await _render_settings_help(cb.message, edit=True)
    elif action in ("email_toggle", "email_blank", "email_attach"):
        fields = {
            "email_toggle": "hourly_email_enabled",
            "email_blank": "hourly_email_send_if_no_changes",
            "email_attach": "hourly_email_attach_documents",
        }
        field = fields[action]
        values = _runtime_settings()
        enabled = not bool(values.get(field))
        ok = await _save_values(
            cb.message, {field: enabled}, "cmd_settings",
            f"{field}={enabled}",
        )
        if ok:
            await _render_settings(cb.message, edit=True)
        await cb.answer(_yes_no(enabled))
        return
    elif action in BOT_SETTING_PROMPTS:
        _settings_waiting[chat_id] = action
        await _prompt_setting(cb.message, action)
        await cb.answer("Введите значение")
        return
    await cb.answer()


# ============================================================
# dl_{id} — скачать PDF
# ============================================================
@router.callback_query(F.data.startswith("dl_"))
async def cb_download_pdf(cb: CallbackQuery):
    """Скачивает PDF через REST и отправляет его документом."""
    file_id = int(cb.data.split("_", 1)[1])
    try:
        row = client.processed_detail(file_id)["item"]
        content = client.download(f"/api/processed/{file_id}/download")
    except RESTError as exc:
        await cb.answer(f"❌ {exc.message}", show_alert=True)
        return

    name = row.get("file_name") or f"file_{file_id}.pdf"
    await cb.answer("📤 Отправляю PDF...")
    try:
        await cb.message.answer_document(
            BufferedInputFile(content, filename=name),
            caption=f"📕 {name}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# src_{id} — скачать исходник
# ============================================================
@router.callback_query(F.data.startswith("src_"))
async def cb_download_source(cb: CallbackQuery):
    """Скачивает конкретную версию исходника."""
    src_id = int(cb.data.split("_", 1)[1])
    try:
        row = client.source(src_id)["item"]
        content = client.download(f"/api/sources/{src_id}/download")
    except RESTError as exc:
        await cb.answer(f"❌ {exc.message}", show_alert=True)
        return

    name = row.get("original_name") or f"source_{src_id}"
    await cb.answer("📤 Отправляю исходник...")
    try:
        await cb.message.answer_document(
            BufferedInputFile(content, filename=name),
            caption=f"📄 v{row.get('version_num')} · {name}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# spdf_{id} — скачать PDF по исходнику
# ============================================================
@router.callback_query(F.data.startswith("spdf_"))
async def cb_source_pdf(cb: CallbackQuery):
    """Скачивает PDF, связанный с исходником."""
    src_id = int(cb.data.split("_", 1)[1])
    try:
        row = client.source(src_id)["item"]
        content = client.download(f"/api/sources/{src_id}/pdf")
    except RESTError as exc:
        await cb.answer(f"❌ {exc.message}", show_alert=True)
        return

    stem = (row.get("original_name") or f"source_{src_id}").rsplit(".", 1)[0]
    name = f"{stem}.pdf"
    await cb.answer("📤 Отправляю PDF...")
    try:
        await cb.message.answer_document(
            BufferedInputFile(content, filename=name),
            caption=f"📕 {row.get('original_name')}",
        )
    except Exception as e:
        await cb.message.answer(f"❌ {e}")


# ============================================================
# ver_{id} — версии файла
# ============================================================
async def _show_versions(message: Message, src_id: int, page: int = 0,
                         edit: bool = False):
    """Экран версий файла с кнопками скачивания и email."""
    try:
        data = client.source_versions(src_id)
    except RESTError:
        return False

    row = data
    versions = data["items"]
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
    try:
        has_pdf = client.source_pdf_exists(src_id)
    except RESTError:
        has_pdf = False
    if has_pdf:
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
        f"<h2>📄 {_esc(_short(row['original_name'], 60))}</h2>"
        f"<blockquote>📁 <code>{_esc(row['path_in_seafile'])}</code></blockquote>"
        f"{table}"
        f"<p>Стр. {page + 1}/{pages} · версий: {len(versions)}</p>"
    )
    kb_rows.append(_global_nav_row())
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if edit:
        await _edit_rich(message, html, kb)
    else:
        await _send_rich(message, html, kb)
    return True


@router.callback_query(F.data.startswith("ver_"))
async def cb_versions(cb: CallbackQuery):
    """Открывает список версий исходника."""
    src_id = int(cb.data.split("_", 1)[1])
    if not await _show_versions(cb.message, src_id, page=0, edit=False):
        await cb.answer("❌ Файл не найден", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("vpg_"))
async def cb_versions_page(cb: CallbackQuery):
    """Пагинация версий."""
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
# mail_{id} - Отправка версии (исходник + PDF)
# ============================================================
@router.callback_query(F.data.startswith("mail_"))
async def cb_mail_version(cb: CallbackQuery):
    """Просит REST отправить версию и показывает результат."""
    src_id = int(cb.data.split("_", 1)[1])
    await cb.answer("📨 Отправляю...")
    try:
        result = client.email_source(src_id)
        ok = result.get("ok", False)
        error = result.get("error")
    except RESTError as exc:
        await cb.message.answer(f"❌ {exc.message}")
        return
    if ok:
        await cb.message.answer(
            f"✅ Отправлено на {settings.email_to or '(EMAIL_TO не задан)'}"
        )
    else:
        await cb.message.answer(f"❌ {error or 'Ошибка отправки (см. лог)'}")


# ============================================================
# mailp_{id} - Отправка processed (PDF + исходник)
# ============================================================
@router.callback_query(F.data.startswith("mailp_"))
async def cb_mail_processed(cb: CallbackQuery):
    """Отправляет письмо по обработанному файлу."""
    file_id = int(cb.data.split("_", 1)[1])
    await cb.answer("📨 Отправляю...")
    try:
        result = client.email_processed(file_id)
        ok = result.get("ok", False)
        error = result.get("error")
    except RESTError as exc:
        await cb.message.answer(f"❌ {exc.message}")
        return
    if ok:
        await cb.message.answer(
            f"✅ Отправлено на {settings.email_to or '(EMAIL_TO не задан)'}"
        )
    else:
        await cb.message.answer(f"❌ {error or 'Ошибка отправки (см. лог)'}")


# ============================================================
# mailall_{id} - Все версии на email
# ============================================================
@router.callback_query(F.data.startswith("mailall_"))
async def cb_mail_all(cb: CallbackQuery):
    """Отправляет все версии файла одним запросом."""
    src_id = int(cb.data.split("_", 1)[1])
    await cb.answer("📨 Отправляю все версии...")
    try:
        result = client.email_source_all(src_id)
    except RESTError as exc:
        await cb.message.answer(f"❌ {exc.message}")
        return

    sent = result.get("sent", 0)
    total = result.get("total", 0)
    if sent == total:
        await cb.message.answer(f"✅ Отправлено {sent}/{total} версий")
    else:
        error = result.get("error")
        suffix = f": {error}" if error else " (см. лог)"
        await cb.message.answer(f"⚠️ Отправлено {sent}/{total}{suffix}")


@router.message(F.text)
async def handle_search_text(message: Message):
    """Ловит ввод настроек, затем текст после /search или кнопки поиска."""
    chat_id = message.chat.id
    if chat_id in _settings_waiting:
        key = _settings_waiting.pop(chat_id)
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            await message.answer("Изменение настроек отменено.")
            return
        if await _apply_settings_value(message, key, text):
            await _render_settings(message)
        return

    if chat_id not in _search_waiting:
        return
    _search_waiting.discard(chat_id)
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        await message.answer("Поиск отменён.")
        return
    await _render_search(message, text)
