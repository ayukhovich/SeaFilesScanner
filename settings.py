"""Настройки приложения.

Основной источник — config.yaml. Для полей, которых нет в YAML, используются
.env и переменные окружения. `APP_CONFIG_FILE` позволяет указать другой YAML.
"""
import json
import os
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


def _normalize_extension_env() -> None:
    """Поддерживает старый формат списков расширений через запятую."""
    for name in ("ALLOWED_EXTENSIONS", "CONVERT_EXTENSIONS", "SOURCE_EXTENSIONS"):
        raw = os.environ.get(name)
        if not raw or raw.lstrip().startswith("["):
            continue
        # pydantic-settings разбирает complex-поля до валидаторов, поэтому
        # старую строку ".docx,.xlsx" заранее превращаем в JSON-массив.
        values = [item.strip() for item in raw.split(",") if item.strip()]
        os.environ[name] = json.dumps(values)


_normalize_extension_env()

# Импорт после нормализации окружения: config_loader не должен зависеть от
# порядка загрузки .env, но Settings должен получить уже исправленные списки.
from config_loader import CONFIG_FILE, load_raw_config, settings_values  # noqa: E402

CONFIG_PATH = CONFIG_FILE
# Значения из YAML передаются в Settings явно и поэтому имеют приоритет над .env.
CONFIG_DATA = settings_values(load_raw_config(CONFIG_PATH))

if not ENV_PATH.exists() and not CONFIG_PATH.exists():
    import warnings
    warnings.warn(
        f"No .env or config.yaml in {ENV_PATH.parent}; "
        "copy config.example.yaml to config.yaml and fill required values.",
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
    """Все настройки приложения; config.yaml перекрывает .env."""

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
        description="Интервал добавочного импорта и scan worker, минут",
    )
    scan_max_upload_mb: int = Field(
        default=128,
        description="Максимальный размер файла для загрузки в REST, МБ",
    )
    scan_upload_timeout_sec: int = Field(
        default=300,
        description="Таймаут HTTP-запроса при загрузке файла в REST, сек",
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
        default=(
            ".pdf", ".docx", ".doc", ".xlsx", ".xls",
            ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp",
        ),
        description="Разрешённые форматы для вебхука",
    )
    convert_extensions: tuple[str, ...] = Field(
        default=(
            ".docx", ".doc", ".xlsx", ".xls",
            ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp",
        ),
        description="Форматы, которые конвертируются в PDF",
    )
    source_extensions: tuple[str, ...] = Field(
        default=(
            ".docx", ".doc", ".xlsx", ".xls",
            ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp",
        ),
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
    scan_weekday_enabled: bool = Field(default=True)
    scan_weekday_start_hour: int = Field(default=8)
    scan_weekday_end_hour: int = Field(default=22)
    scan_weekend_enabled: bool = Field(default=False)
    scan_weekend_start_hour: int = Field(default=10)
    scan_weekend_end_hour: int = Field(default=21)

    # ==================== Тексты Telegram ====================
    morning_report_header: str = "☀️ 1. В предыдущем дне было обнаружено следующее изменения:"
    evening_report_header: str = "🌙 2. В течении дня были обнаружены следующие изменения:"
    periodic_report_header: str = "🔄 Обнаружены новые изменения в Seafile:"

    # ==================== Лимиты ====================
    file_versions_limit: int = Field(5)
    max_table_rows: int = Field(50)
    email_max_attachment_mb: int = Field(20)

    # ==================== FastAPI / Web ====================
    api_host: str = Field("0.0.0.0")
    api_port: int = Field(8000)
    log_level: str = Field("INFO")

    # ==================== REST core (Flask) ====================
    rest_api_host: str = Field("127.0.0.1")
    rest_api_port: int = Field(8001)
    rest_api_url: str = Field("http://127.0.0.1:8001")
    rest_api_public_url: str = Field("")
    rest_api_token: str = Field("change-me")

    # Optional REST login credentials. Empty values fall back to WEB_UI_USER/WEB_UI_PASSWORD.
    rest_api_user: str = Field("")
    rest_api_password: str = Field("")
    rest_api_session_ttl_minutes: int = Field(480)

    # ==================== Email ====================
    email_enabled: bool = Field(default=True)
    smtp_host: str = Field(default="smtp.yandex.ru")
    smtp_port: int = Field(default=465)
    smtp_user: str = Field(default="a.yukhovich@yandex.ru")
    smtp_password: str = Field(default="faaevqanjnhfnrej")
    email_from: str = Field(default="a.yukhovich@yandex.ru")
    email_to: str = Field(default="a.yukhovich@gmail.com")
    email_subject_prefix: str = Field(default="[Seafile Bot]")
    hourly_email_enabled: bool = Field(default=True)
    hourly_email_interval_hours: int = Field(default=1)
    site_url: str = Field(default="http://bsprogrammer01.tail518eb3.ts.net:8090/")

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
    @field_validator("seafile_url", "site_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        """Убирает завершающие слэши, чтобы URL не дублировал «//»."""
        return v.rstrip("/")

    @field_validator("allowed_extensions", "convert_extensions", "source_extensions",
                     mode="before")
    @classmethod
    def _normalize_ext(cls, v):
        """Приводит расширения к нижнему регистру и формату «.ext»."""
        if isinstance(v, str):
            v = [x.strip() for x in v.split(",") if x.strip()]
        return tuple(
            x.lower() if x.startswith(".") else f".{x.lower()}"
            for x in v
        )

    @field_validator("libreoffice_bin")
    @classmethod
    def _validate_libreoffice(cls, v: str) -> str:
        """Проверяет путь к LibreOffice и при необходимости ищет его сам."""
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
        """Требует токен, пару логин/пароль или сохранённый кэш токена."""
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
        """Print key settings for diagnostics (ASCII only)."""
        print("=" * 70)
        print("Seafile Bot settings")
        print("=" * 70)
        print(f"  ENV_PATH               : {ENV_PATH}")
        print(f"  ENV_PATH exists        : {ENV_PATH.exists()}")
        print(f"  CONFIG_PATH            : {CONFIG_PATH}")
        print(f"  CONFIG_PATH exists     : {CONFIG_PATH.exists()}")
        print(f"  SEAFILE_URL            : {self.seafile_url}")
        print(f"  SEAFILE_USERNAME       : {self.seafile_username or '(not set)'}")
        print(f"  SEAFILE_TOKEN set      : {bool(self.seafile_token)}")
        print(f"  SEAFILE_PASSWORD set   : {bool(self.seafile_password)}")
        print(f"  BOT_TOKEN set          : {bool(self.bot_token)}")
        print(f"  REST_API_URL           : {self.rest_api_url}")
        print(f"  REST_API_HOST          : {self.rest_api_host}")
        print(f"  REST_API_PORT          : {self.rest_api_port}")
        print(f"  REST_API_TOKEN set     : {bool(self.rest_api_token)}")
        print(f"  REST_API_USER          : {self.rest_api_user or '(fallback to WEB_UI_USER)'}")
        print(f"  REST_API_PASSWORD set  : {bool(self.rest_api_password)}")
        print(f"  REST_SESSION_TTL_MIN   : {self.rest_api_session_ttl_minutes}")
        print(f"  API_HOST               : {self.api_host}")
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


# Единственный экземпляр на процесс: остальные модули импортируют этот объект.
# ensure_dirs() создаёт рабочие каталоги до старта REST, бота и worker-ов.
settings = Settings(**CONFIG_DATA) if CONFIG_DATA else Settings()
settings.ensure_dirs()


def resolve_local_path(path: str | Path | None) -> Path | None:
    """Возвращает абсолютный путь; относительные считаются от DOWNLOAD_DIR."""
    if not path:
        return None
    # В БД старые записи могут содержать Windows-пути и префикс downloads/;
    # нормализуем их, чтобы файл находился независимо от ОС.
    p = Path(str(path).replace("\\", "/"))
    if p.is_absolute():
        return p
    parts = p.parts
    if parts and parts[0] in {settings.download_dir.name, "downloads"}:
        p = Path(*parts[1:]) if len(parts) > 1 else Path()
    return settings.download_dir / p