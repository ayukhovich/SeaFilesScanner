"""
Все настройки приложения.
Значения берутся из .env (приоритет) или переменных окружения ОС.

Ключевые новые поля:
  INPUT_FOLDER  — откуда брать исходники для тестовой конвертации
  DOWNLOAD_DIR  — куда писать PDF и версии исходников
"""
import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ============================================================
# Загрузка .env с приоритетом над системными переменными
# ============================================================
ENV_PATH = Path(__file__).resolve().parent / ".env"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH, override=True)
else:
    import warnings
    warnings.warn(
        f"⚠️  Файл .env не найден: {ENV_PATH}\n"
        f"    Используются переменные окружения ОС или значения по умолчанию.",
        stacklevel=2,
    )


# ============================================================
# Автоопределение пути к LibreOffice
# ============================================================
def _detect_libreoffice() -> str:
    """Ищет soffice/soffice.exe в типичных местах для текущей ОС."""
    candidates = []

    if sys.platform == "win32":
        for base in (
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
            r"C:\Tools\LibreOffice\program\soffice.exe",
        ):
            candidates.append(base)
    elif sys.platform == "darwin":
        candidates.append("/Applications/LibreOffice.app/Contents/MacOS/soffice")

    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    for c in candidates:
        if Path(c).exists():
            return c

    return "soffice"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ==================== Seafile ====================
    seafile_url: str = Field(..., description="Базовый URL Seafile")
    seafile_timeout: int = Field(15, description="Таймаут HTTP-запросов (сек)")

    # Вариант A: готовый токен
    seafile_token: str | None = Field(default=None)

    # Вариант B: логин/пароль
    seafile_username: str | None = Field(default=None)
    seafile_password: str | None = Field(default=None)

    # Кэш токена
    seafile_token_cache_file: Path = Field(default=Path(".seafile_token_cache"))

    # ==================== Telegram ====================
    bot_token: str = Field(..., description="Токен Telegram-бота")

    # ==================== Файловая система ====================
    # Откуда брать исходники (для тестовой конвертации и вебхука)
    input_folder: Path = Field(
        default=Path("test_input"),
        description="Папка с исходниками (откуда брать)",
    )
    # Куда писать PDF и версии
    download_dir: Path = Field(
        default=Path("downloads"),
        description="Папка для PDF и версий исходников",
    )
    db_path: Path = Field(default=Path("bot.db"))

    # ==================== Импорт и логи ====================
    import_interval_minutes: int = Field(
        default=30,
        description="Интервал добавочного импорта, минут",
    )
    log_dir: Path = Field(
        default=Path("logs"),
        description="Каталог логов (в Docker — /logs)",
    )
    log_max_files: int = Field(
        default=100,
        description="Сколько файлов логов хранить на компонент",
    )

    # ==================== Форматы ====================
    allowed_extensions: tuple[str, ...] = Field(
        default=(".pdf", ".docx", ".doc", ".xlsx", ".xls"),
        description="Разрешённые форматы для вебхука",
    )
    convert_extensions: tuple[str, ...] = Field(
        default=(".docx", ".doc", ".xlsx", ".xls"),
        description="Форматы, которые конвертируются в PDF",
    )
    source_extensions: tuple[str, ...] = Field(
        default=(".docx", ".doc", ".xlsx", ".xls"),
        description="Форматы, которые сохраняются как исходники с версиями",
    )

    # ==================== LibreOffice ====================
    libreoffice_bin: str = Field(default_factory=_detect_libreoffice)
    convert_timeout_sec: int = Field(120)

    # ==================== Планировщик ====================
    periodic_report_interval_minutes: int = Field(10)
    morning_report_hour: int = Field(9)
    morning_report_minute: int = Field(5)
    evening_report_hour: int = Field(18)
    evening_report_minute: int = Field(5)

    # ==================== Тексты Telegram ====================
    morning_report_header: str = "☀️ 1. В предыдущем дне было обнаружено следующее изменения:"
    evening_report_header: str = "🌙 2. В течении дня были обнаружены следующие изменения:"
    periodic_report_header: str = "🔄 Обнаружены новые изменения в Seafile:"

    # ==================== Лимиты ====================
    file_versions_limit: int = Field(5)
    max_table_rows: int = Field(50)
    email_max_attachment_mb: int = Field(20)

    # ==================== FastAPI ====================
    api_host: str = Field("0.0.0.0")
    api_port: int = Field(8000)
    log_level: str = Field("INFO")

    # ==================== Email ====================
    email_enabled: bool = Field(default=False)
    smtp_host: str = Field(default="smtp.gmail.com")
    smtp_port: int = Field(default=587)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")
    email_from: str = Field(default="")
    email_to: str = Field(default="")
    email_subject_prefix: str = Field(default="[Seafile Bot]")

    # ==================== Web UI ====================
    web_ui_enabled: bool = Field(default=True)
    web_ui_title: str = Field(default="Seafile Bot — Web UI")
    web_ui_base_url: str = Field(default="http://localhost:8000")
    web_ui_user: str = Field(default="admin")
    web_ui_password: str = Field(default="changeme")

    # ==================== Тестовый режим ====================
    enable_test_endpoints: bool = Field(default=False)
    test_output_dir: Path = Field(default=Path("test_output"))
    test_include_subdirs: bool = Field(default=True)
    test_skip_existing: bool = Field(default=True)

    # ============================================================
    # Валидаторы
    # ============================================================
    @field_validator("seafile_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("allowed_extensions", "convert_extensions", "source_extensions",
                     mode="before")
    @classmethod
    def _normalize_ext(cls, v):
        if isinstance(v, str):
            v = [x.strip() for x in v.split(",") if x.strip()]
        return tuple(
            x.lower() if x.startswith(".") else f".{x.lower()}"
            for x in v
        )

    @field_validator("libreoffice_bin")
    @classmethod
    def _validate_libreoffice(cls, v: str) -> str:
        if not v:
            return _detect_libreoffice()
        p = Path(v)
        if p.is_absolute() and not p.exists():
            import warnings
            warnings.warn(
                f"⚠️  LIBREOFFICE_BIN не найден: {v}\n"
                f"    Пробую автоопределение...",
                stacklevel=2,
            )
            detected = _detect_libreoffice()
            warnings.warn(f"    Использую: {detected}", stacklevel=2)
            return detected
        return v

    @model_validator(mode="after")
    def _check_credentials(self):
        has_token = bool(self.seafile_token)
        has_creds = bool(self.seafile_username and self.seafile_password)
        cache_path = self.seafile_token_cache_file
        if not cache_path.is_absolute():
            cache_path = ENV_PATH.parent / cache_path
        has_cache = cache_path.exists()
        if not (has_token or has_creds or has_cache):
            raise ValueError(
                "Задайте SEAFILE_TOKEN, либо пару "
                "SEAFILE_USERNAME + SEAFILE_PASSWORD в .env"
            )
        return self

    # ============================================================
    # Утилиты
    # ============================================================
    def ensure_dirs(self) -> None:
        """Создаёт INPUT_FOLDER, DOWNLOAD_DIR, LOG_DIR и каталоги БД."""
        for p in (self.input_folder, self.download_dir,
                  self.test_output_dir, self.log_dir, self.db_path.parent):
            p.mkdir(parents=True, exist_ok=True)

    def libreoffice_available(self) -> bool:
        """Проверяет, доступен ли LibreOffice по указанному пути."""
        p = Path(self.libreoffice_bin)
        if p.is_absolute():
            return p.exists()
        return shutil.which(self.libreoffice_bin) is not None

    def debug_print(self) -> None:
        """Печать ключевых настроек (для отладки)."""
        print("=" * 70)
        print("🔧 Настройки Seafile Bot")
        print("=" * 70)
        print(f"  ENV_PATH               : {ENV_PATH}")
        print(f"  ENV_PATH exists        : {ENV_PATH.exists()}")
        print(f"  SEAFILE_URL            : {self.seafile_url}")
        print(f"  SEAFILE_USERNAME       : {self.seafile_username or '(not set)'}")
        print(f"  SEAFILE_TOKEN set      : {bool(self.seafile_token)}")
        print(f"  SEAFILE_PASSWORD set   : {bool(self.seafile_password)}")
        print(f"  BOT_TOKEN set          : {bool(self.bot_token)}")
        print(f"  API_PORT               : {self.api_port}")
        print(f"  INPUT_FOLDER           : {self.input_folder.resolve()}")
        print(f"  DOWNLOAD_DIR           : {self.download_dir.resolve()}")
        print(f"  DB_PATH                : {self.db_path.resolve()}")
        print(f"  LIBREOFFICE_BIN        : {self.libreoffice_bin}")
        print(f"  LibreOffice available  : {self.libreoffice_available()}")
        print(f"  CONVERT_TIMEOUT_SEC    : {self.convert_timeout_sec}")
        print(f"  CONVERT_EXTENSIONS     : {self.convert_extensions}")
        print(f"  WEB_UI_ENABLED         : {self.web_ui_enabled}")
        print(f"  EMAIL_ENABLED          : {self.email_enabled}")
        print("=" * 70)


# Единственный экземпляр на всё приложение
settings = Settings()
settings.ensure_dirs()


def resolve_local_path(path: str | Path | None) -> Path | None:
    """Возвращает абсолютный путь; относительные считаются от DOWNLOAD_DIR."""
    if not path:
        return None
    p = Path(str(path).replace("\\", "/"))
    if p.is_absolute():
        return p
    parts = p.parts
    if parts and parts[0] in {settings.download_dir.name, "downloads"}:
        p = Path(*parts[1:]) if len(parts) > 1 else Path()
    return settings.download_dir / p