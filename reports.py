import logging
from datetime import datetime, timedelta
from pathlib import Path
from tabulate import tabulate
from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.enums import ParseMode

from settings import settings
from database import (
    get_unnotified_processed, get_unnotified_deleted,
    mark_notified, get_all_tg_users, get_db,
)
from email_sender import send_email

logger = logging.getLogger(__name__)


# ==================== Telegram-отчёты ====================
async def send_periodic_report(bot: Bot):
    users = get_all_tg_users()
    if not users:
        return
    processed = get_unnotified_processed()
    deleted = get_unnotified_deleted()
    if not processed and not deleted:
        return

    lines = [settings.periodic_report_header, ""]
    buttons = []

    if processed:
        lines.append("📥 **Добавленные/Измененные:**")
        data = [[r["id"], r["file_name"], r["created_at"][:16], r["action"]]
                for r in processed]
        lines.append(f"```\n{tabulate(data, headers=['ID', 'Файл', 'Дата', 'Действие'], tablefmt='simple')}\n```")
        for r in processed:
            buttons.append([InlineKeyboardButton(
                text=f"Скачать [{r['id']}] {r['file_name'][:20]}",
                callback_data=f"dl_{r['id']}",
            )])

    if deleted:
        lines.append("🗑 **Удаленные:**")
        data = [[r["id"], r["original_name"], r["deleted_at"][:16]] for r in deleted]
        lines.append(f"```\n{tabulate(data, headers=['ID', 'Имя', 'Дата'], tablefmt='simple')}\n```")

    text = "\n".join(lines)
    kb = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None

    for chat_id in users:
        try:
            await bot.send_message(chat_id, text, reply_markup=kb,
                                   parse_mode=ParseMode.MARKDOWN)
        except Exception as e:
            logger.error(f"periodic → {chat_id}: {e}")

    if processed:
        mark_notified("processed_files", [r["id"] for r in processed])
    if deleted:
        mark_notified("deleted_files", [r["id"] for r in deleted])


async def send_daily_report(bot: Bot, is_morning: bool):
    users = get_all_tg_users()
    if not users:
        return
    now = datetime.now()
    if is_morning:
        start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        header = settings.morning_report_header
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now
        header = settings.evening_report_header

    with get_db() as conn:
        p = conn.execute("SELECT * FROM processed_files WHERE created_at >= ? AND created_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()
        d = conn.execute("SELECT * FROM deleted_files WHERE deleted_at >= ? AND deleted_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()

    lines = [header, ""]
    if p:
        lines.append("📥 Изменения:")
        data = [[r["file_name"], r["action"]] for r in p]
        lines.append(f"```\n{tabulate(data, headers=['Файл', 'Действие'], tablefmt='simple')}\n```")
    if d:
        lines.append("🗑 Удаления:")
        data = [[r["original_name"]] for r in d]
        lines.append(f"```\n{tabulate(data, headers=['Имя'], tablefmt='simple')}\n```")
    if not p and not d:
        lines.append("_Изменений не обнаружено._")

    text = "\n".join(lines)
    for chat_id in users:
        try:
            await bot.send_message(chat_id, text, parse_mode=ParseMode.MARKDOWN)
        except Exception as e:
            logger.error(f"daily → {chat_id}: {e}")


# ==================== HTML-отчёты (для Web UI и Email) ====================
def _rows_to_html_table(rows, headers, links=None):
    parts = ["<table class='files'><tr>"]
    parts += [f"<th>{h}</th>" for h in headers]
    parts.append("</tr>")
    for r in rows:
        parts.append("<tr>")
        for i, _ in enumerate(headers):
            val = r[i]
            if links and i in links and val is not None:
                val = links[i](val, r)
            parts.append(f"<td>{val}</td>")
        parts.append("</tr>")
    parts.append("</table>")
    return "".join(parts)


def build_periodic_report_html() -> str:
    with get_db() as conn:
        p = conn.execute("SELECT * FROM processed_files WHERE notified = 0 ORDER BY created_at DESC").fetchall()
        d = conn.execute("SELECT * FROM deleted_files WHERE notified = 0 ORDER BY deleted_at DESC").fetchall()
    if not p and not d:
        return "<p>Нет новых изменений.</p>"
    parts = []
    if p:
        parts.append("<h4>📥 Добавленные / Изменённые</h4>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["file_name"], r["action"], r["created_at"][:16]] for r in p],
            ["ID", "Файл", "Действие", "Дата"],
            links={0: lambda v, r: f"<a href='/web/download/pdf-by-id/{v}'>📥 {v}</a>"},
        ))
    if d:
        parts.append("<h4>🗑 Удалённые</h4>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["original_name"], r["deleted_at"][:16]] for r in d],
            ["ID", "Имя", "Дата"],
        ))
    return "".join(parts)


def build_daily_report_html(is_morning: bool) -> str:
    now = datetime.now()
    if is_morning:
        start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        header = settings.morning_report_header
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now
        header = settings.evening_report_header
    with get_db() as conn:
        p = conn.execute("SELECT * FROM processed_files WHERE created_at >= ? AND created_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()
        d = conn.execute("SELECT * FROM deleted_files WHERE deleted_at >= ? AND deleted_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()
    parts = [f"<h4>{header}</h4>"]
    if not p and not d:
        parts.append("<p><i>Изменений не обнаружено.</i></p>")
        return "".join(parts)
    if p:
        parts.append("<h5>📥 Изменения</h5>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["file_name"], r["action"], r["created_at"][:16]] for r in p],
            ["ID", "Файл", "Действие", "Дата"],
            links={0: lambda v, r: f"<a href='/web/download/pdf-by-id/{v}'>📥 {v}</a>"},
        ))
    if d:
        parts.append("<h5>🗑 Удаления</h5>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["original_name"], r["deleted_at"][:16]] for r in d],
            ["ID", "Имя", "Дата"],
        ))
    return "".join(parts)


# ==================== Email-отчёт ====================
async def send_daily_email_report():
    if not settings.email_enabled:
        return
    now = datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now
    with get_db() as conn:
        p = conn.execute("SELECT * FROM processed_files WHERE created_at >= ? AND created_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()
        d = conn.execute("SELECT * FROM deleted_files WHERE deleted_at >= ? AND deleted_at < ?",
                         (start.isoformat(), end.isoformat())).fetchall()

    parts = [
        "<h2>📊 Ежедневная статистика Seafile</h2>",
        f"<p><b>Период:</b> {start.strftime('%Y-%m-%d %H:%M')} — {end.strftime('%Y-%m-%d %H:%M')}</p>",
    ]
    if p:
        parts.append("<h3>📥 Добавленные / Изменённые</h3>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["original_name"], r["action"], r["created_at"][:16]] for r in p],
            ["ID", "Файл", "Действие", "Дата"],
        ))
    if d:
        parts.append("<h3>🗑 Удалённые</h3>")
        parts.append(_rows_to_html_table(
            [[r["id"], r["original_name"], r["deleted_at"][:16]] for r in d],
            ["ID", "Имя", "Дата"],
        ))
    if not p and not d:
        parts.append("<p><i>Изменений не обнаружено.</i></p>")

    limit_bytes = settings.email_max_attachment_mb * 1024 * 1024
    total, attachments = 0, []
    for r in p:
        if r["local_path"] and Path(r["local_path"]).exists():
            size = Path(r["local_path"]).stat().st_size
            if total + size <= limit_bytes:
                attachments.append(Path(r["local_path"]))
                total += size
            else:
                parts.append(f"<p>⚠️ <b>{r['file_name']}</b> пропущен (лимит email).</p>")

    send_email(
        subject=f"Ежедневная статистика · {now.strftime('%Y-%m-%d')}",
        body_html="".join(parts),
        attachments=attachments,
    )