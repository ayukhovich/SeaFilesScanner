"""SQLAlchemy-модели; имена таблиц и колонок совместимы со старой схемой SQLite."""
from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Базовый класс для всех таблиц приложения."""


class TgUser(Base):
    """Chat id подписчиков Telegram-отчётов."""
    __tablename__ = "tg_users"

    chat_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    added_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )


class BotLog(Base):
    """Журнал действий Telegram-бота: команды, отчёты и ошибки отправки."""

    __tablename__ = "bot_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    chat_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="ok")  # ok | error | info
    details: Mapped[str | None] = mapped_column(String)
    error: Mapped[str | None] = mapped_column(String)

    __table_args__ = (
        Index("idx_bot_log_created", "created_at"),
        Index("idx_bot_log_status", "status"),
        Index("idx_bot_log_action", "action"),
        Index("idx_bot_log_chat", "chat_id"),
    )


class ProcessedFile(Base):
    """PDF и другие обработанные файлы, отправленные пользователям."""

    __tablename__ = "processed_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_name: Mapped[str | None] = mapped_column(String)
    original_name: Mapped[str | None] = mapped_column(String)
    path_in_seafile: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    file_created_at: Mapped[str | None] = mapped_column(String)
    local_path: Mapped[str | None] = mapped_column(String)
    repo_id: Mapped[str | None] = mapped_column(String)
    action: Mapped[str | None] = mapped_column(String)
    notified: Mapped[int | None] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String)
    crc32: Mapped[str | None] = mapped_column(String)
    source_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_files.id", ondelete="SET NULL")
    )

    __table_args__ = (
        Index("idx_processed_notified", "notified"),
        Index("idx_processed_orig", "original_name"),
        Index("idx_processed_source_file", "source_file_id"),
        Index("idx_processed_path", "path_in_seafile"),
        Index("idx_processed_created", "created_at"),
        Index("idx_processed_path_sha", "path_in_seafile", "sha256"),
        Index("idx_processed_repo_path", "repo_id", "path_in_seafile"),
    )


class DeletedFile(Base):
    """События удаления файлов из Seafile."""

    __tablename__ = "deleted_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_name: Mapped[str | None] = mapped_column(String)
    path_in_seafile: Mapped[str | None] = mapped_column(String)
    deleted_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    notified: Mapped[int | None] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index("idx_deleted_notified", "notified"),
        Index("idx_deleted_deleted_at", "deleted_at"),
    )


class SourceFile(Base):
    """Версии исходных документов (stem_vN.ext) с хэшами для дедупликации."""

    __tablename__ = "source_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_name: Mapped[str] = mapped_column(String, nullable=False)
    file_ext: Mapped[str | None] = mapped_column(String)
    path_in_seafile: Mapped[str | None] = mapped_column(String)
    repo_id: Mapped[str | None] = mapped_column(String)
    commit_id: Mapped[str | None] = mapped_column(String)
    version_num: Mapped[int | None] = mapped_column(Integer)
    local_path: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    file_created_at: Mapped[str | None] = mapped_column(String)
    sha256: Mapped[str | None] = mapped_column(String)
    crc32: Mapped[str | None] = mapped_column(String)

    __table_args__ = (
        UniqueConstraint("repo_id", "path_in_seafile", "commit_id"),
        Index("idx_source_repo_path", "repo_id", "path_in_seafile"),
        Index("idx_source_sha", "sha256"),
        Index("idx_source_path", "path_in_seafile"),
        Index("idx_source_orig", "original_name"),
        Index("idx_source_created", "created_at"),
        Index("idx_source_path_sha", "path_in_seafile", "sha256"),
    )


class TestConversion(Base):
    """История конвертаций/импорта, включая пропуски и ошибки."""

    __tablename__ = "test_conversions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_path: Mapped[str] = mapped_column(String, nullable=False)
    source_name: Mapped[str] = mapped_column(String, nullable=False)
    source_ext: Mapped[str | None] = mapped_column(String)
    source_size: Mapped[int | None] = mapped_column(Integer)
    pdf_path: Mapped[str | None] = mapped_column(String)
    pdf_size: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str | None] = mapped_column(String)
    error: Mapped[str | None] = mapped_column(String)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String)
    crc32: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )


class ScanRun(Base):
    """Один запуск scan worker-а: время, источник и итоговые счётчики."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    finished_at: Mapped[str | None] = mapped_column(String)
    status: Mapped[str | None] = mapped_column(String, default="running")
    source: Mapped[str | None] = mapped_column(String)
    # Обновляется воркером, пока запуск жив: по нему отличаем работу от
    # зависшего запуска после падения/перезагрузки.
    heartbeat_at: Mapped[str | None] = mapped_column(String)
    total: Mapped[int | None] = mapped_column(Integer, default=0)
    success: Mapped[int | None] = mapped_column(Integer, default=0)
    failed: Mapped[int | None] = mapped_column(Integer, default=0)
    skipped: Mapped[int | None] = mapped_column(Integer, default=0)
    copied: Mapped[int | None] = mapped_column(Integer, default=0)
    added: Mapped[int | None] = mapped_column(Integer, default=0)
    changed: Mapped[int | None] = mapped_column(Integer, default=0)
    converted: Mapped[int | None] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String)

    __table_args__ = (Index("idx_scan_runs_started", "started_at"),)


class ScanFile(Base):
    """Результат обработки отдельного файла в рамках ScanRun."""

    __tablename__ = "scan_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="CASCADE"), nullable=False
    )
    original_name: Mapped[str | None] = mapped_column(String)
    path_in_seafile: Mapped[str | None] = mapped_column(String)
    action: Mapped[str | None] = mapped_column(String)
    status: Mapped[str | None] = mapped_column(String)
    pdf_name: Mapped[str | None] = mapped_column(String)
    error: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )

    __table_args__ = (
        Index("idx_scan_files_run", "run_id"),
        Index("idx_scan_files_created", "created_at"),
        Index("idx_scan_files_run_action", "run_id", "action"),
    )


class PdfDiff(Base):
    """Cached visual PDF diff for a pair of source versions."""

    __tablename__ = "pdf_diffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    left_source_id: Mapped[int] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False
    )
    right_source_id: Mapped[int] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False
    )
    left_pdf_id: Mapped[int | None] = mapped_column(
        ForeignKey("processed_files.id", ondelete="SET NULL")
    )
    right_pdf_id: Mapped[int | None] = mapped_column(
        ForeignKey("processed_files.id", ondelete="SET NULL")
    )
    local_path: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )

    __table_args__ = (
        UniqueConstraint("left_source_id", "right_source_id"),
        Index("idx_pdf_diffs_pair", "left_source_id", "right_source_id"),
    )


class AppSetting(Base):
    """Рабочие настройки, которые пользователь меняет через веб-интерфейс."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str | None] = mapped_column(String)
    updated_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )


class EmailLog(Base):
    """Журнал попыток отправки email: кому, зачем и с каким результатом."""

    __tablename__ = "email_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    status: Mapped[str] = mapped_column(String)  # sent | failed | skipped
    reason: Mapped[str] = mapped_column(String)  # hourly_report | daily_report | ...
    mail_type: Mapped[str] = mapped_column(String, default="unscheduled")  # planned | unscheduled
    recipients: Mapped[str | None] = mapped_column(String)
    subject: Mapped[str | None] = mapped_column(String)
    message_body: Mapped[str | None] = mapped_column(String)  # текст письма (HTML)
    details: Mapped[str | None] = mapped_column(String)
    error: Mapped[str | None] = mapped_column(String)  # только сообщение, без traceback
    attachments: Mapped[int | None] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index("idx_email_log_created", "created_at"),
        Index("idx_email_log_status", "status"),
        Index("idx_email_log_reason", "reason"),
        Index("idx_email_log_type", "mail_type"),
    )


class SettingsChangeLog(Base):
    """Журнал изменений рабочих настроек и шаблонов писем."""

    __tablename__ = "settings_change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[str | None] = mapped_column(
        String, server_default=func.current_timestamp()
    )
    scope: Mapped[str] = mapped_column(String)  # settings | email-templates
    source: Mapped[str | None] = mapped_column(String)
    changes: Mapped[str] = mapped_column(String)  # JSON: key -> {old, new}

    __table_args__ = (
        Index("idx_settings_change_created", "created_at"),
        Index("idx_settings_change_scope", "scope"),
    )
