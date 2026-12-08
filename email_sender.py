"""
Отправка email:
- PDF (processed_files)
- исходник + PDF (source_files)
Несколько получателей — из EMAIL_TO (через запятую).
"""
import logging
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from settings import settings
from database import get_db

logger = logging.getLogger(__name__)


# ============================================================
# Утилиты
# ============================================================
def _parse_recipients() -> list[str]:
    raw = (settings.email_to or "").replace(";", ",")
    return [e.strip() for e in raw.split(",") if e.strip()]


def send_email(subject: str, body_html: str,
               attachments: list[Path] | None = None,
               to: list[str] | None = None) -> bool:
    if not settings.email_enabled:
        logger.info("Email отключён (EMAIL_ENABLED=false)")
        return False

    recipients = to or _parse_recipients()
    if not recipients:
        logger.error("Email: не задан EMAIL_TO")
        return False
    if not (settings.smtp_user and settings.smtp_password):
        logger.error("Email: не заданы SMTP_USER/SMTP_PASSWORD")
        return False

    try:
        msg = MIMEMultipart()
        msg["Subject"] = subject
        msg["From"] = settings.email_from or settings.smtp_user
        msg["To"] = ", ".join(recipients)
        msg.attach(MIMEText(body_html, "html", "utf-8"))

        for att in (attachments or []):
            if not att.exists():
                logger.warning(f"Вложение не найдено: {att}")
                continue
            with open(att, "rb") as f:
                part = MIMEApplication(f.read())
                part.add_header("Content-Disposition", "attachment",
                                filename=att.name)
                msg.attach(part)

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as s:
            s.starttls()
            s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)

        logger.info(f"📧 Отправлено '{subject}' → {', '.join(recipients)} "
                    f"(вложений: {len(attachments or [])})")
        return True
    except Exception as e:
        logger.error(f"Ошибка отправки email: {e}")
        return False


def _find_pdf_for_source(source_row) -> Path | None:
    """PDF из processed_files для того же файла (по path_in_seafile, потом по имени)."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT local_path FROM processed_files
            WHERE path_in_seafile = ?
            ORDER BY id DESC LIMIT 1
        """, (source_row["path_in_seafile"],)).fetchone()

        if not row or not row["local_path"] or not Path(row["local_path"]).exists():
            row = conn.execute("""
                SELECT local_path FROM processed_files
                WHERE original_name = ?
                ORDER BY id DESC LIMIT 1
            """, (source_row["original_name"],)).fetchone()

    if row and row["local_path"] and Path(row["local_path"]).exists():
        return Path(row["local_path"])
    return None


def _find_source_for_processed(processed_row):
    """Последняя версия исходника для записи processed_files."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT * FROM source_files
            WHERE path_in_seafile = ?
            ORDER BY version_num DESC LIMIT 1
        """, (processed_row["path_in_seafile"],)).fetchone()
        if row:
            return row

        row = conn.execute("""
            SELECT * FROM source_files
            WHERE original_name = ?
            ORDER BY version_num DESC LIMIT 1
        """, (processed_row["original_name"],)).fetchone()
        return row


# ============================================================
# Отправка версии ИСХОДНИКА (исходник + PDF)
# ============================================================
def send_source_version(source_row) -> bool:
    """
    Отправляет версию исходника (Word/Excel/PDF) + связанный PDF (если есть).
    Тема: [sea-bot] <file> версия N от YYYY-MM-DD HH:MM
    """
    local_path = Path(source_row["local_path"])
    if not local_path.exists():
        logger.error(f"Файл не найден: {local_path}")
        return False

    created = (source_row["created_at"] or "")[:16].replace("T", " ")
    subject = (
        f"{settings.email_subject_prefix} "
        f"{source_row['original_name']} "
        f"версия {source_row['version_num']} от {created}"
    )

    attachments: list[Path] = [local_path]
    pdf_path = _find_pdf_for_source(source_row)
    if pdf_path:
        attachments.append(pdf_path)

    pdf_note = (
        f"<p>📕 PDF: <code>{pdf_path.name}</code> (вложен)</p>"
        if pdf_path else
        "<p>📕 PDF: <i>не найден для этой версии</i></p>"
    )

    body = f"""
    <h2>{source_row['original_name']}</h2>
    <p><b>Версия:</b> {source_row['version_num']}<br>
       <b>Дата версии:</b> {created}<br>
       <b>Размер исходника:</b> {source_row['file_size']} байт<br>
       <b>Путь:</b> <code>{source_row['path_in_seafile']}</code><br>
       <b>SHA-256:</b> <code>{source_row['sha256'] or '-'}</code><br>
       <b>CRC32:</b> <code>{source_row['crc32'] or '-'}</code></p>
    {pdf_note}
    <p>Все файлы во вложении.</p>
    """

    return send_email(subject=subject, body_html=body, attachments=attachments)


# ============================================================
# Отправка ИЗМЕНЁННОГО файла (PDF + исходник)
# ============================================================
def send_processed_file(processed_row) -> bool:
    """
    Отправляет запись из processed_files:
    - PDF из local_path;
    - исходник из source_files (последняя версия для того же path_in_seafile).
    Тема: [sea-bot] <original_name> версия N от YYYY-MM-DD HH:MM
    """
    pdf_path = Path(processed_row["local_path"]) if processed_row["local_path"] else None
    if not pdf_path or not pdf_path.exists():
        logger.error(f"PDF не найден: {pdf_path}")
        return False

    src_row = _find_source_for_processed(processed_row)
    created = (processed_row["created_at"] or "")[:16].replace("T", " ")

    if src_row:
        version_num = src_row["version_num"]
        subject = (
            f"{settings.email_subject_prefix} "
            f"{processed_row['original_name']} "
            f"версия {version_num} от {created}"
        )
    else:
        version_num = None
        subject = (
            f"{settings.email_subject_prefix} "
            f"{processed_row['original_name']} "
            f"от {created}"
        )

    attachments: list[Path] = [pdf_path]
    src_note = "<p>📄 Исходник: <i>не найден</i></p>"
    if src_row:
        src_path = Path(src_row["local_path"])
        if src_path.exists():
            attachments.append(src_path)
            src_note = (f"<p>📄 Исходник: <code>{src_path.name}</code> "
                        f"(версия {src_row['version_num']}, вложен)</p>")

    body = f"""
    <h2>{processed_row['original_name']}</h2>
    <p><b>Действие:</b> {processed_row['action']}<br>
       <b>Дата:</b> {created}<br>
       <b>Путь:</b> <code>{processed_row['path_in_seafile']}</code><br>
       <b>PDF:</b> <code>{pdf_path.name}</code></p>
    {src_note}
    <p>Все файлы во вложении.</p>
    """

    return send_email(subject=subject, body_html=body, attachments=attachments)