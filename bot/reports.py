"""Плановые отчёты, которые бот отправляет в Telegram.

Используются rich-сообщения Telegram: настоящие таблицы, заголовки и
инлайн-кнопки вместо monstrous text-таблиц в markdown.
"""
import html
import logging
import re

from aiogram import Bot
from aiogram.types import (
    InputRichMessage, InlineKeyboardButton, InlineKeyboardMarkup,
)

from bot.api import api
from bot.event_log import log_event
from clients.rest_client import RESTError
from settings import settings

logger = logging.getLogger(__name__)


def _esc(value) -> str:
    """Экранирует данные из REST для HTML Telegram."""
    return html.escape(str(value or ""), quote=False)


def _short(value, limit: int = 34) -> str:
    """Обрезает длинные имена файлов для таблиц и кнопок."""
    text = str(value or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _site_url() -> str:
    """Возвращает базовый URL сайта из рабочих настроек (для ссылок)."""
    try:
        return str(api.app_settings().get("site_url") or "").rstrip("/")
    except RESTError:
        return ""


def _source_link(file_id, base: str) -> str:
    """Делает кликабельный ID файла, ведущий на карточку в webReact."""
    label = _esc(f"#{file_id}")
    if not base:
        return label
    url = html.escape(f"{base}/sources?source={file_id}", quote=True)
    return f'<a href="{url}">{label}</a>'


def _table(headers, rows, aligns=None, raw_cols=()) -> str:
    """Собирает rich-таблицу с шапкой и чередованием строк."""
    parts = ['<table bordered striped compact><thead><tr>']
    parts.extend(f"<th>{_esc(h)}</th>" for h in headers)
    parts.append("</tr></thead><tbody>")
    for row in rows:
        parts.append("<tr>")
        for i, value in enumerate(row):
            align = f' align="{aligns[i]}"' if aligns and i < len(aligns) and aligns[i] else ""
            cell = str(value) if i in raw_cols else _esc(value)
            parts.append(f"<td{align}>{cell}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def _trim_rich(text: str, limit: int = 3800) -> str:
    """Обрезает rich-HTML по границе строки таблицы, не ломая разметку."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    pos = cut.rfind("</tr>")
    if pos > limit // 2:
        cut = cut[: pos + 5]
    else:
        pos = cut.rfind("</p>")
        if pos > limit // 2:
            cut = cut[: pos + 4]
    for tag in ("p", "blockquote", "thead", "tbody", "table"):
        if f"<{tag}" in cut and f"</{tag}>" not in cut:
            cut += f"</{tag}>"
    return cut + "<p><i>… показано только начало отчёта</i></p>"


def _report_to_rich(raw_html: str, title: str) -> str:
    """Преобразует HTML отчёта REST в формат Telegram rich-сообщения."""
    text = re.sub(r"<table[^>]*>", "<table bordered striped compact>", raw_html or "")
    text = re.sub(r"\s+class=['\"][^'\"]*['\"]", "", text)
    return _trim_rich(
        f"<h2>{_esc(title)}</h2>"
        f"<blockquote>Сводка подготовлена REST-ядром</blockquote>{text}"
    )


def _keyboard(rows) -> InlineKeyboardMarkup | None:
    """Собирает клавиатуру, если есть хотя бы одна кнопка."""
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def send_periodic_report(bot: Bot) -> None:
    """Отправляет накопленные события всем зарегистрированным чатам."""
    try:
        users = api.get_tg_users()
        pending = api.notifications_pending()
    except RESTError as exc:
        logger.error("Periodic report: %s", exc.message)
        log_event("report_periodic", status="error", error=exc.message)
        return
    if not users:
        return

    processed = pending.get("processed") or []
    deleted = pending.get("deleted") or []
    if not processed and not deleted:
        return

    html_parts = [
        "<h2>🔔 Новые изменения</h2>",
        "<blockquote>За период с момента последней рассылки</blockquote>",
    ]
    buttons = []

    base_url = _site_url()
    if processed:
        rows = [
            [
                _source_link(row["id"], base_url),
                _short(row["file_name"], 38),
                _esc((row["created_at"] or "")[:16]),
                _esc(row["action"]),
            ]
            for row in processed[:20]
        ]
        html_parts.append("<h3>📥 Добавленные / изменённые</h3>")
        html_parts.append(
            _table(
                ["ID", "Файл", "Дата", "Действие"], rows,
                aligns=["right", "left", "left", "left"], raw_cols=(0,),
            )
        )
        if len(processed) > 20:
            html_parts.append(f"<p><i>… и ещё {len(processed) - 20}</i></p>")
        for row in processed[:12]:
            buttons.append([
                InlineKeyboardButton(
                    text=f"📥 #{row['id']} · {_short(row['file_name'], 18)}",
                    callback_data=f"dl_{row['id']}",
                )
            ])

    if deleted:
        rows = [
            [
                _esc(row["id"]),
                _short(row["original_name"], 38),
                _esc((row["deleted_at"] or "")[:16]),
            ]
            for row in deleted[:20]
        ]
        html_parts.append("<h3>🗑 Удалённые</h3>")
        html_parts.append(
            _table(
                ["ID", "Имя", "Дата"], rows,
                aligns=["right", "left", "left"],
            )
        )
        if len(deleted) > 20:
            html_parts.append(f"<p><i>… и ещё {len(deleted) - 20}</i></p>")

    buttons.append([
        InlineKeyboardButton(text="📊 Статистика", callback_data="st_processed"),
        InlineKeyboardButton(text="⚙️ Настройки", callback_data="cfg_open"),
    ])
    rich = InputRichMessage(html=_trim_rich("".join(html_parts)))
    keyboard = _keyboard(buttons)

    delivered = False
    for chat_id in users:
        try:
            await bot.send_rich_message(
                chat_id=chat_id, rich_message=rich, reply_markup=keyboard
            )
            delivered = True
            log_event("report_periodic", chat_id=chat_id, details="Rich-отчёт отправлен")
        except Exception as exc:
            logger.error("periodic -> %s: %s", chat_id, exc)
            log_event(
                "report_periodic", status="error", chat_id=chat_id,
                details="Не удалось отправить отчёт", error=str(exc),
            )

    # Подтверждаем события только если хотя бы одна отправка удалась.
    if delivered:
        try:
            api.notifications_ack(
                [row["id"] for row in processed],
                [row["id"] for row in deleted],
            )
        except RESTError as exc:
            logger.error("Could not acknowledge notifications: %s", exc.message)


async def send_daily_report(bot: Bot, is_morning: bool) -> None:
    """Отправляет утренний или вечерний rich-отчёт."""
    try:
        users = api.get_tg_users()
        raw_html = api.report_morning() if is_morning else api.report_evening()
    except RESTError as exc:
        logger.error("Daily report: %s", exc.message)
        log_event("report_daily", status="error", error=exc.message)
        return
    if not users:
        return

    title = "☀️ Утренний отчёт · вчера" if is_morning else "🌙 Вечерний отчёт · сегодня"
    rich = InputRichMessage(html=_report_to_rich(raw_html, title))
    keyboard = _keyboard([[
        InlineKeyboardButton(text="📊 Статистика", callback_data="st_processed"),
        InlineKeyboardButton(text="📈 Другие отчёты", callback_data="reports_open"),
    ]])

    for chat_id in users:
        try:
            await bot.send_rich_message(
                chat_id=chat_id, rich_message=rich, reply_markup=keyboard
            )
            log_event("report_daily", chat_id=chat_id, details="Rich-отчёт отправлен")
        except Exception as exc:
            logger.error("daily -> %s: %s", chat_id, exc)
            log_event(
                "report_daily", status="error", chat_id=chat_id,
                details="Не удалось отправить отчёт", error=str(exc),
            )


async def send_daily_email_report() -> None:
    """Запускает ежедневный email-отчёт через REST, если email включён."""
    if not settings.email_enabled:
        return
    try:
        api.report_email_test()
    except RESTError as exc:
        logger.error("Daily email report: %s", exc.message)


async def send_hourly_email_report() -> None:
    """Запускает почасовой email-отчёт; решение о отправке принимает REST."""
    try:
        api.report_hourly_email()
    except RESTError as exc:
        logger.error("Hourly email report: %s", exc.message)
