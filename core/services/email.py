"""Отправка email с PDF, версиями исходников и ежедневными отчётами."""
import logging
import smtplib
import time
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from core import repo
from core.services.storage import existing_path, missing_file_message
from settings import settings

logger = logging.getLogger(__name__)

# В БД пишем только короткое сообщение; traceback остаётся в файловом логе.
EXECUTION_ERROR_MESSAGE = "Ошибка выполнения при отправке письма"
SMTP_TIMEOUT_SEC = 10
SMTP_ATTEMPTS = 2
SMTP_ERROR_LIMIT = 300


def _smtp_error(exc: Exception) -> str:
    """Короткая причина сбоя SMTP для ответа клиенту и журнала писем."""
    text = " ".join(str(exc).split())
    if not text:
        return EXECUTION_ERROR_MESSAGE
    if len(text) > SMTP_ERROR_LIMIT:
        text = text[:SMTP_ERROR_LIMIT] + "…"
    return f"SMTP {settings.smtp_host}:{settings.smtp_port}: {text}"


def _connect_smtp():
    """Подключается к SMTP с таймаутом и одной повторной попыткой."""
    last_error: Exception | None = None
    for attempt in range(SMTP_ATTEMPTS):
        try:
            smtp = smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SEC
            )
            smtp.starttls()
            smtp.login(settings.smtp_user, settings.smtp_password)
            return smtp
        except (OSError, smtplib.SMTPConnectError,
                smtplib.SMTPServerDisconnected) as exc:
            last_error = exc
            if attempt + 1 < SMTP_ATTEMPTS:
                logger.warning("SMTP attempt %s failed: %s", attempt + 1, exc)
                time.sleep(1)
                continue
            raise last_error


def _mail_type(reason: str, mail_type: str | None) -> str:
    """Отчёты по расписанию считаем плановыми, остальные рассылки — ручными."""
    if mail_type:
        return mail_type
    return "planned" if reason in ("hourly_report", "daily_report") else "unscheduled"


def _parse_recipients() -> list[str]:
    """Разбирает EMAIL_TO, поддерживая запятые и точки с запятой."""
    raw = (settings.email_to or "").replace(";", ",")
    return [item.strip() for item in raw.split(",") if item.strip()]


def configured_recipients() -> list[str]:
    """Возвращает получателей по умолчанию (для пометок о пропуске отправки)."""
    return _parse_recipients()


def configured_recipients_string() -> str | None:
    """Строка получателей по умолчанию для журнала."""
    recipients = configured_recipients()
    return ", ".join(recipients) if recipients else None


def log_email_attempt(
    status: str,
    reason: str,
    recipients: str | None = None,
    subject: str | None = None,
    details: str | None = None,
    error: str | None = None,
    attachments: int = 0,
    mail_type: str | None = None,
    message_body: str | None = None,
) -> None:
    """Пишет результат попытки отправки в БД; сбой лога не ломает отправку."""
    try:
        repo.add_email_log(
            status=status,
            reason=reason,
            recipients=recipients,
            subject=subject,
            details=details,
            error=error,
            attachments=attachments,
            mail_type=_mail_type(reason, mail_type),
            message_body=message_body,
        )
    except Exception as exc:
        logger.warning("Could not write email log: %s", exc)


def send_email(
    subject: str,
    body_html: str,
    attachments: list[Path] | None = None,
    to: list[str] | None = None,
    reason: str = "other",
    details: str | None = None,
    mail_type: str | None = None,
) -> tuple[bool, str | None]:
    """Отправляет HTML-письмо с вложениями.

    Возвращает (ok, error_message). Все исходы (sent/failed/skipped) пишутся
    в журнал: когда, кому, тип рассылки, текст письма и результат.
    """
    recipients = to or configured_recipients()
    recipient_string = ", ".join(recipients) if recipients else None
    send_type = _mail_type(reason, mail_type)

    if not settings.email_enabled:
        error = "Отправка email отключена в настройках (EMAIL_ENABLED=false)"
        logger.info("Email disabled (EMAIL_ENABLED=false)")
        log_email_attempt("skipped", reason, recipient_string, subject,
                          details=details, error=error, mail_type=send_type,
                          message_body=body_html)
        return False, error

    if not recipients:
        error = "Не настроен адрес получателя (EMAIL_TO)"
        logger.error("Email: EMAIL_TO is not configured")
        log_email_attempt("skipped", reason, None, subject,
                          details=details, error=error, mail_type=send_type,
                          message_body=body_html)
        return False, error
    if not (settings.smtp_user and settings.smtp_password):
        error = "Не настроены параметры SMTP (логин/пароль)"
        logger.error("Email: SMTP_USER/SMTP_PASSWORD are not configured")
        log_email_attempt("skipped", reason, recipient_string, subject,
                          details=details, error=error, mail_type=send_type,
                          message_body=body_html)
        return False, error

    try:
        message = MIMEMultipart()
        message["Subject"] = subject
        message["From"] = settings.email_from or settings.smtp_user
        message["To"] = ", ".join(recipients)
        message.attach(MIMEText(body_html, "html", "utf-8"))

        # Отсутствующие файлы пропускаем: письмо с остальными вложениями полезнее,
        # чем полный отказ отправки. Состояние фиксируем в логе.
        for attachment in attachments or []:
            if not attachment.exists():
                missing_file_message(
                    "Вложение",
                    local_path=attachment,
                    name=attachment.name,
                )
                continue
            with open(attachment, "rb") as handle:
                part = MIMEApplication(handle.read())
            part.add_header(
                "Content-Disposition", "attachment", filename=attachment.name
            )
            message.attach(part)

        smtp = _connect_smtp()
        try:
            smtp.send_message(message)
        except Exception:
            smtp.close()
            raise
        else:
            try:
                smtp.quit()
            except Exception:
                smtp.close()

        logger.info(
            "Email sent '%s' -> %s (attachments: %s)",
            subject,
            recipient_string,
            len(attachments or []),
        )
        log_email_attempt("sent", reason, recipient_string, subject,
                          details=details, attachments=len(attachments or []),
                          mail_type=send_type, message_body=body_html)
        return True, None
    except Exception as exc:
        error_message = _smtp_error(exc)
        logger.error("Email send failed: %s", exc)
        log_email_attempt("failed", reason, recipient_string, subject,
                          details=details, error=error_message,
                          attachments=len(attachments or []),
                          mail_type=send_type, message_body=body_html)
        return False, error_message


def _find_pdf_for_source(source_row: dict) -> Path | None:
    """Ищет PDF, соответствующий конкретной версии исходника."""
    row = repo.get_processed_pdf_for_source(source_row)
    return existing_path(row.get("local_path")) if row else None


def send_source_version(source_row: dict) -> tuple[bool, str | None]:
    """Отправляет исходник и связанный PDF для одной версии."""
    source_path = existing_path(source_row.get("local_path"))
    if not source_path:
        message = missing_file_message(
            "Исходный файл",
            local_path=source_row.get("local_path"),
            name=source_row.get("original_name"),
            path_in_seafile=source_row.get("path_in_seafile"),
            record_id=source_row.get("id"),
        )
        log_email_attempt(
            "failed", "source_version", configured_recipients_string(),
            details=source_row.get("path_in_seafile"), error=message,
        )
        return False, message

    created = (source_row.get("created_at") or "")[:16].replace("T", " ")
    subject = (
        f"{settings.email_subject_prefix} "
        f"{source_row.get('original_name')} "
        f"версия {source_row.get('version_num')} от {created}"
    )

    attachments: list[Path] = [source_path]
    pdf_path = _find_pdf_for_source(source_row)
    if pdf_path:
        attachments.append(pdf_path)
        pdf_note = f"<p>PDF: <code>{pdf_path.name}</code> (attached)</p>"
    else:
        pdf_note = "<p>PDF: <i>not found for this version</i></p>"

    body = f"""
    <h2>{source_row.get('original_name')}</h2>
    <p><b>Version:</b> {source_row.get('version_num')}<br>
       <b>Version date:</b> {created}<br>
       <b>Source size:</b> {source_row.get('file_size')} bytes<br>
       <b>Path:</b> <code>{source_row.get('path_in_seafile')}</code><br>
       <b>SHA-256:</b> <code>{source_row.get('sha256') or '-'}</code><br>
       <b>CRC32:</b> <code>{source_row.get('crc32') or '-'}</code></p>
    {pdf_note}
    <p>All files are attached.</p>
    """
    details = (
        f"Исходник id={source_row.get('id')}, версия "
        f"{source_row.get('version_num')}, {source_row.get('path_in_seafile')}"
    )
    return send_email(subject=subject, body_html=body, attachments=attachments,
                      reason="source_version", details=details)


def send_processed_file(processed_row: dict) -> tuple[bool, str | None]:
    """Отправляет PDF и последнюю версию исходника для обработанного файла."""
    pdf_path = existing_path(processed_row.get("local_path"))
    if not pdf_path:
        message = missing_file_message(
            "PDF",
            local_path=processed_row.get("local_path"),
            name=processed_row.get("file_name") or processed_row.get("original_name"),
            path_in_seafile=processed_row.get("path_in_seafile"),
            record_id=processed_row.get("id"),
        )
        log_email_attempt(
            "failed", "processed_file", configured_recipients_string(),
            details=processed_row.get("path_in_seafile"), error=message,
        )
        return False, message

    source_row = repo.get_latest_source_for_processed(processed_row)
    created = (processed_row.get("created_at") or "")[:16].replace("T", " ")

    if source_row:
        version_num = source_row.get("version_num")
        subject = (
            f"{settings.email_subject_prefix} "
            f"{processed_row.get('original_name')} "
            f"версия {version_num} от {created}"
        )
    else:
        subject = (
            f"{settings.email_subject_prefix} "
            f"{processed_row.get('original_name')} от {created}"
        )

    attachments: list[Path] = [pdf_path]
    source_note = "<p>Source: <i>not found</i></p>"
    if source_row:
        source_path = existing_path(source_row.get("local_path"))
        if source_path:
            attachments.append(source_path)
            source_note = (
                f"<p>Source: <code>{source_path.name}</code> "
                f"(version {source_row.get('version_num')}, attached)</p>"
            )

    body = f"""
    <h2>{processed_row.get('original_name')}</h2>
    <p><b>Action:</b> {processed_row.get('action')}<br>
       <b>Date:</b> {created}<br>
       <b>Path:</b> <code>{processed_row.get('path_in_seafile')}</code><br>
       <b>PDF:</b> <code>{pdf_path.name}</code></p>
    {source_note}
    <p>All files are attached.</p>
    """
    details = (
        f"PDF id={processed_row.get('id')}, "
        f"{processed_row.get('path_in_seafile')}, действие "
        f"{processed_row.get('action')}"
    )
    return send_email(subject=subject, body_html=body, attachments=attachments,
                      reason="processed_file", details=details)
