"""HTML-отчёты, общие для бота, REST и web UI."""
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from core import repo
from core.services import app_settings, email_templates, schedule
from core.services.email import (
    configured_recipients_string,
    log_email_attempt,
    send_email,
)
from core.services.storage import existing_path
from settings import settings


def _db_bound(moment: datetime) -> str:
    """Граница периода в формате SQLite CURRENT_TIMESTAMP: UTC, пробел вместо T."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _human_time(moment: datetime) -> str:
    """Местное время без секунд для сообщений журнала."""
    return moment.strftime("%d.%m %H:%M")


def _human_wait(seconds: int) -> str:
    """Остаток времени до отправки в читаемом виде."""
    minutes = max(1, round(seconds / 60))
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} мин"
    return f"{hours} ч {rest} мин" if rest else f"{hours} ч"


def _rows_to_html_table(rows, headers, safe_columns=()) -> str:
    """Строит простую HTML-таблицу и экранирует все значения."""
    parts = ["<table class='files'><tr>"]
    parts += [f"<th>{escape(str(header))}</th>" for header in headers]
    parts.append("</tr>")
    for row in rows:
        parts.append("<tr>")
        for index, _ in enumerate(headers):
            value = row[index]
            if value is None:
                value = ""
            value = str(value) if index in safe_columns else escape(str(value))
            parts.append(f"<td>{value}</td>")
        parts.append("</tr>")
    parts.append("</table>")
    return "".join(parts)


def build_periodic_report_html() -> str:
    """Отчёт по событиям, которые ещё не были отправлены в Telegram."""
    processed = repo.get_unnotified_processed()
    deleted = repo.get_unnotified_deleted()
    if not processed and not deleted:
        return "<p>Нет новых изменений.</p>"

    parts: list[str] = []
    if processed:
        parts.append("<h4>Добавленные / Изменённые</h4>")
        parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["file_name"], row["action"], row["created_at"][:16]]
                    for row in processed
                ],
                ["ID", "Файл", "Действие", "Дата"],
            )
        )
    if deleted:
        parts.append("<h4>Удалённые</h4>")
        parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["original_name"], row["deleted_at"][:16]]
                    for row in deleted
                ],
                ["ID", "Имя", "Дата"],
            )
        )
    return "".join(parts)


def _period_bounds(is_morning: bool) -> tuple[datetime, datetime, str]:
    """Утренний отчёт — за прошлый день, вечерний — за текущий."""
    now = datetime.now()
    if is_morning:
        start = (now - timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        end = start + timedelta(days=1)
        header = settings.morning_report_header
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now
        header = settings.evening_report_header
    return start, end, header


def build_daily_report_html(is_morning: bool) -> str:
    """HTML для утреннего или вечернего отчёта за выбранный период."""
    start, end, header = _period_bounds(is_morning)
    processed = repo.get_processed_for_period(_db_bound(start), _db_bound(end))
    deleted = repo.get_deleted_for_period(_db_bound(start), _db_bound(end))

    parts = [f"<h4>{escape(header)}</h4>"]
    if not processed and not deleted:
        parts.append("<p><i>Изменений не обнаружено.</i></p>")
        return "".join(parts)
    if processed:
        parts.append("<h5>Изменения</h5>")
        parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["file_name"], row["action"], row["created_at"][:16]]
                    for row in processed
                ],
                ["ID", "Файл", "Действие", "Дата"],
            )
        )
    if deleted:
        parts.append("<h5>Удаления</h5>")
        parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["original_name"], row["deleted_at"][:16]]
                    for row in deleted
                ],
                ["ID", "Имя", "Дата"],
            )
        )
    return "".join(parts)


def send_daily_email_report(mail_type: str | None = None) -> bool:
    """Отправляет ежедневный email-отчёт и соблюдает лимит вложений."""
    send_type = mail_type or "planned"
    if not settings.email_enabled:
        log_email_attempt(
            "skipped", "daily_report", configured_recipients_string(),
            error="Отправка email отключена в настройках (EMAIL_ENABLED=false)",
            mail_type=send_type,
        )
        return False

    now = datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now
    processed = repo.get_processed_for_period(_db_bound(start), _db_bound(end))
    deleted = repo.get_deleted_for_period(_db_bound(start), _db_bound(end))

    content_parts: list[str] = []
    if processed:
        content_parts.append("<h3>Добавленные / Изменённые</h3>")
        content_parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["original_name"], row["action"], row["created_at"][:16]]
                    for row in processed
                ],
                ["ID", "Файл", "Действие", "Дата"],
            )
        )
    if deleted:
        content_parts.append("<h3>Удалённые</h3>")
        content_parts.append(
            _rows_to_html_table(
                [
                    [row["id"], row["original_name"], row["deleted_at"][:16]]
                    for row in deleted
                ],
                ["ID", "Имя", "Дата"],
            )
        )
    if not processed and not deleted:
        content_parts.append("<p><i>Изменений не обнаружено.</i></p>")

    # Вложения добавляем по одному, пока суммарный размер не достигнет лимита;
    # остальные файлы перечисляем в письме без вложения.
    limit_bytes = settings.email_max_attachment_mb * 1024 * 1024
    total, attachments = 0, []
    for row in processed:
        path = Path(row["local_path"]) if row["local_path"] else None
        if path and path.exists():
            size = path.stat().st_size
            if total + size <= limit_bytes:
                attachments.append(path)
                total += size
            else:
                content_parts.append(
                    f"<p><b>{escape(row['file_name'])}</b> "
                    "пропущен (лимит email).</p>"
                )

    values = {
        "date": now.strftime("%Y-%m-%d"),
        "period_start": start.strftime("%Y-%m-%d %H:%M"),
        "period_end": end.strftime("%Y-%m-%d %H:%M"),
        "rows": "".join(content_parts),
        "count": len(processed) + len(deleted),
    }
    subject = email_templates.render("email_daily_subject", **values)
    ok, _error = send_email(
        subject=subject,
        body_html=email_templates.render("email_daily_body", **values),
        attachments=attachments,
        reason="daily_report",
        details=f"Период {values['period_start']} — {values['period_end']}; "
                f"записей: {values['count']}",
        mail_type=mail_type,
    )
    return ok


def _hourly_source_link(row: dict, site_url: str) -> str:
    """Строит ссылку на карточку источника в веб-интерфейсе."""
    source_id = row.get("source_file_id")
    base = escape(site_url, quote=True)
    if source_id:
        return f'<a href="{base}/sources?source={int(source_id)}">Открыть</a>'
    return f'<a href="{base}/sources">Исходники</a>'


def send_hourly_email_report(
    mail_type: str | None = None,
) -> tuple[bool, bool, str | None]:
    """Отправляет email с добавленными/изменёнными файлами за период."""
    values = app_settings.get_effective()
    recipients = configured_recipients_string()
    send_type = mail_type or "planned"
    if not values["hourly_email_enabled"]:
        message = "Почасовая отправка email отключена"
        log_email_attempt("skipped", "hourly_report", recipients,
                          details=message, error=message, mail_type=send_type)
        return True, False, message
    if not settings.email_enabled:
        message = "Отправка email отключена в настройках"
        log_email_attempt("skipped", "hourly_report", recipients,
                          details=message, error=message, mail_type=send_type)
        return False, False, message

    now = datetime.now()
    last_sent = app_settings.get_last_sent_at()
    if send_type == "planned":
        decision = schedule.email_send_decision(values, now, last_sent)
        if not decision["allowed"]:
            next_send = datetime.fromisoformat(decision["next_send_at"])
            interval_hours = int(decision["interval_hours"])
            when = (
                f"не раньше {_human_time(next_send)} "
                f"(через {_human_wait(decision['wait_seconds'])})"
            )
            if decision["reason"] == "interval-not-elapsed":
                message = (
                    "Письмо не отправлено: после последней отправки "
                    f"{_human_time(last_sent) if last_sent else '—'} прошло меньше "
                    f"{interval_hours} ч. Следующая попытка {when}"
                )
            elif decision["reason"] == "outside-window":
                window = decision["window"]
                message = (
                    "Письмо не отправлено: сейчас вне окна отправки "
                    f"{window['start_hour']:02d}:00–{window['end_hour']:02d}:00. "
                    f"Следующая попытка {when}"
                )
            elif decision["reason"] in ("weekday-disabled", "weekend-disabled"):
                day_type = (
                    "по будням" if decision["reason"] == "weekday-disabled"
                    else "по выходным"
                )
                message = (
                    f"Письмо не отправлено: рассылка {day_type} отключена. "
                    f"Следующая попытка {when}"
                )
            else:
                message = (
                    f"Письмо не отправлено: отправка по расписанию запрещена. "
                    f"Следующая попытка {when}"
                )
            log_email_attempt(
                "skipped", "hourly_report", recipients,
                details=(
                    f"Проверка: {_human_time(now)}; последняя отправка: "
                    f"{_human_time(last_sent) if last_sent else 'нет'}; "
                    f"интервал: {interval_hours} ч; "
                    f"следующая попытка: {_human_time(next_send)}"
                ),
                error=message, mail_type=send_type,
            )
            return True, False, message

    interval = timedelta(
        hours=int(
            values[
                "hourly_email_weekday_interval_hours"
                if now.weekday() < 5
                else "hourly_email_weekend_interval_hours"
            ]
        )
    )

    # Берём период с последней успешной отправки, чтобы не терять файлы
    # при пропусках/задержках планировщика. Если отправок ещё не было —
    # смотрим назад на один интервал.
    start = last_sent if (last_sent and last_sent <= now) else now - interval
    processed = [
        row
        for row in repo.get_processed_for_period(_db_bound(start), _db_bound(now))
        if (row.get("action") or "") in ("add", "edit", "convert")
    ]

    if (
        not processed
        and send_type == "planned"
        and not values["hourly_email_send_if_no_changes"]
    ):
        message = "Нет изменений за период"
        log_email_attempt(
            "skipped", "hourly_report", recipients,
            details=f"Период {start} — {now}; файлов: 0",
            error=message, mail_type=send_type,
        )
        app_settings.mark_sent(now)
        return True, False, message

    content_parts: list[str] = []
    if processed:
        rows = [
            [
                escape(str(row.get("original_name") or row.get("file_name") or "")),
                escape(str(row.get("action") or "")),
                escape(str(row.get("created_at") or "")[:16]),
                _hourly_source_link(row, values["site_url"]),
            ]
            for row in processed
        ]
        content_parts.append(
            _rows_to_html_table(
                rows,
                ["Файл", "Действие", "Дата", "Источник"],
                safe_columns=(3,),
            )
        )
    else:
        content_parts.append("<p><i>Изменений не обнаружено.</i></p>")

    attachments: list[Path] = []
    if values["hourly_email_attach_documents"]:
        limit_bytes = settings.email_max_attachment_mb * 1024 * 1024
        total = 0
        for row in processed:
            path = existing_path(row.get("local_path"))
            if not path:
                continue
            size = path.stat().st_size
            if total + size <= limit_bytes:
                attachments.append(path)
                total += size
            else:
                name = row.get("original_name") or row.get("file_name") or ""
                content_parts.append(
                    f"<p><b>{escape(str(name))}</b> пропущен (лимит email).</p>"
                )

    template_values = {
        "prefix": settings.email_subject_prefix,
        "period_start": start.strftime("%Y-%m-%d %H:%M"),
        "period_end": now.strftime("%Y-%m-%d %H:%M"),
        "date": now.strftime("%Y-%m-%d"),
        "rows": "".join(content_parts),
        "count": len(processed),
    }
    subject = email_templates.render("email_hourly_subject", **template_values)
    ok, error = send_email(
        subject=subject,
        body_html=email_templates.render("email_hourly_body", **template_values),
        attachments=attachments,
        reason="hourly_report",
        details=f"Период {template_values['period_start']} — "
                f"{template_values['period_end']}; файлов: {template_values['count']}; "
                f"вложений: {len(attachments)}",
        mail_type=mail_type,
    )
    if ok:
        app_settings.mark_sent(now)
    return ok, True, error
