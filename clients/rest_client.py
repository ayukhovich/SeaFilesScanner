"""HTTP-клиент REST core для бота, web UI и scan worker."""
from pathlib import Path
from urllib.parse import quote

import httpx


class RESTError(RuntimeError):
    """Ошибка REST: status=0 означает сетевую недоступность сервера."""

    def __init__(self, status: int, message: str):
        """Сохраняет HTTP-статус (0 — сеть) и текст ошибки."""
        super().__init__(message)
        self.status = status
        self.message = message


class RESTClient:
    """Тонкая обёртка над httpx с единым форматом ошибок и авторизацией."""

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = 60.0,
        public_base_url: str | None = None,
    ):
        """Создаёт httpx-клиент с Bearer-токеном из аргументов или настроек."""
        from settings import settings

        self.base_url = (base_url or settings.rest_api_url).rstrip("/")
        self.public_base_url = (
            public_base_url
            or getattr(settings, "rest_api_public_url", "")
            or self.base_url
        ).rstrip("/")
        self.token = token if token is not None else settings.rest_api_token
        self.timeout = timeout
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=timeout,
            follow_redirects=False,
        )

    def set_token(self, token: str) -> None:
        """Заменяет токен после логина (общий клиент на процесс)."""
        self.token = token
        self._client.headers["Authorization"] = f"Bearer {token}"

    def close(self) -> None:
        """Закрывает пул соединений httpx."""
        self._client.close()

    def __enter__(self):
        """Контекстный менеджер: клиент готов к запросам."""
        return self

    def __exit__(self, *exc_info):
        """Закрывает соединения при выходе из with."""
        self.close()

    def auth_url(self, path: str) -> str:
        """Ссылка с токеном в query — для скачивания напрямую из браузера."""
        separator = "&" if "?" in path else "?"
        base = self.public_base_url or self.base_url
        return f"{base}{path}{separator}token={quote(self.token, safe='')}"

    def _request(self, method: str, path: str, **kwargs):
        """Выполняет запрос, превращая HTTP/сетевые ошибки в RESTError."""
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise RESTError(0, f"REST unavailable: {exc}") from exc
        if response.status_code >= 400:
            try:
                message = response.json().get("error", response.text)
            except Exception:
                message = response.text
            raise RESTError(response.status_code, message)
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return response.content

    def get(self, path: str, **params):
        """GET-запрос с query-параметрами."""
        return self._request("GET", path, params=params)

    def post(self, path: str, json=None):
        """POST-запрос с JSON-телом."""
        return self._request("POST", path, json=json)

    def put(self, path: str, json=None):
        """PUT-запрос с JSON-телом."""
        return self._request("PUT", path, json=json)

    def post_files(self, path: str, data=None, files=None, timeout: float | None = None):
        """Multipart-загрузка; отдельный timeout нужен для больших файлов."""
        return self._request(
            "POST", path, data=data, files=files, timeout=timeout
        )

    def download(self, path: str) -> bytes:
        """Скачивает бинарный ответ (PDF/исходник)."""
        return self._request("GET", path)

    def save_to(self, path: str, destination: Path) -> Path:
        """Скачивает файл и сохраняет его в указанный путь."""
        content = self.download(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination

    # ----- auth -----
    def login(self, username: str, password: str) -> dict:
        """Логин по паролю; сохраняет выданный сессионный токен."""
        data = self.post(
            "/api/auth/login",
            json={"username": username, "password": password},
        )
        self.set_token(data["access_token"])
        return data

    def logout(self) -> dict:
        """Отзывает текущую сессию (статический токен остаётся рабочим)."""
        return self.post("/api/auth/logout")

    def me(self) -> dict:
        """Проверяет, что текущий токен действителен."""
        return self.get("/api/auth/me")

    # ----- remote scan worker -----
    def scan_start(self, source: str = "remote", total: int | None = None) -> int:
        """Открывает scan-run и возвращает его id; total нужен для прогресса."""
        payload = {"source": source}
        if total is not None:
            payload["total"] = int(total)
        return int(self.post("/api/scan/runs", json=payload)["run_id"])

    def scan_heartbeat(self, run_id: int) -> dict:
        """Продлевает scan-run, пока worker жив (защита от зависания)."""
        return self.post(f"/api/scan/runs/{run_id}/heartbeat", json={})

    def scan_check(
        self, original_name: str, relative_path: str, sha256: str
    ) -> dict:
        """Спрашивает сервер, изменился ли файл и есть ли готовый PDF."""
        return self.post(
            "/api/scan/check",
            json={
                "original_name": original_name,
                "relative_path": relative_path,
                "sha256": sha256,
            },
        )

    def scan_submit(
        self,
        *,
        run_id: int,
        original_name: str,
        relative_path: str,
        sha256: str,
        crc32: str,
        source_size: int,
        status: str,
        duration_ms: int = 0,
        error: str | None = None,
        file_created_at: str | None = None,
        pdf_path: Path | None = None,
        source_path: Path | None = None,
        timeout: float | None = None,
    ) -> dict:
        """Отправляет результат файла: PDF, исходник и метаданные."""
        data = {
            "run_id": str(run_id),
            "original_name": original_name,
            "relative_path": relative_path,
            "sha256": sha256,
            "crc32": crc32,
            "source_size": str(source_size),
            "status": status,
            "duration_ms": str(duration_ms),
        }
        if error:
            data["error"] = str(error)
        if file_created_at:
            data["file_created_at"] = file_created_at

        # httpx читает файлы во время запроса, поэтому дескрипторы закрываем
        # только после завершения post_files (в finally).
        handles = []
        files = {}
        try:
            if pdf_path:
                handle = open(pdf_path, "rb")
                handles.append(handle)
                files["pdf"] = (pdf_path.name, handle, "application/octet-stream")
            if source_path:
                handle = open(source_path, "rb")
                handles.append(handle)
                files["source"] = (
                    source_path.name, handle, "application/octet-stream"
                )
            return self.post_files(
                "/api/scan/submit", data=data, files=files, timeout=timeout
            )
        finally:
            for handle in handles:
                handle.close()

    def scan_finish(self, run_id: int, stats: dict, error: str | None = None) -> dict:
        """Закрывает scan-run с итоговыми счётчиками и ошибкой прохода."""
        payload = {"stats": stats}
        if error:
            payload["error"] = str(error)
        return self.post(f"/api/scan/runs/{run_id}/finish", json=payload)

    # ----- health / users -----
    def health(self) -> dict:
        """Проверка доступности REST и базовых настроек."""
        return self.get("/api/health")

    def get_tg_users(self) -> list[int]:
        """Список chat_id, зарегистрированных для отчётов."""
        items = self.get("/api/tg-users")["items"]
        # Старый REST отдавал числа, новый — объекты {chat_id, added_at}.
        return [
            int(row["chat_id"]) if isinstance(row, dict) else int(row)
            for row in items
        ]

    def add_tg_user(self, chat_id: int) -> dict:
        """Регистрирует чат для плановых отчётов."""
        return self.post("/api/tg-users", json={"chat_id": chat_id})

    def add_bot_log(
        self,
        action: str,
        status: str = "ok",
        chat_id: int | None = None,
        details: str | None = None,
        error: str | None = None,
    ) -> dict:
        """Записывает действие бота в REST-журнал."""
        payload: dict[str, object] = {"action": action, "status": status}
        if chat_id is not None:
            payload["chat_id"] = chat_id
        if details:
            payload["details"] = details
        if error:
            payload["error"] = error
        return self.post("/api/logs/bot", json=payload)

    def notifications_pending(self) -> dict:
        """Неотправленные события для периодического отчёта."""
        return self.get("/api/notifications/pending")

    def notifications_ack(self, processed: list[int], deleted: list[int]) -> dict:
        """Подтверждает, что события уже отправлены."""
        return self.post(
            "/api/notifications/ack",
            json={"processed": processed, "deleted": deleted},
        )

    # ----- stats / files -----
    def stats(self, tab: str = "processed", folder: str | None = None) -> dict:
        """Данные вкладки статистики, опционально с фильтром по папке."""
        params = {"tab": tab}
        if folder:
            params["folder"] = folder
        return self.get("/api/stats", **params)

    def processed(self, limit: int = 100, offset: int = 0) -> dict:
        """Постраничный список обработанных файлов."""
        return self.get("/api/processed", limit=limit, offset=offset)

    def processed_detail(self, file_id: int) -> dict:
        """Карточка обработанного файла вместе с исходниками."""
        return self.get(f"/api/processed/{file_id}")

    def deleted(self, limit: int = 100, offset: int = 0) -> dict:
        """Постраничный список удалённых файлов."""
        return self.get("/api/deleted", limit=limit, offset=offset)

    def search(
        self, query: str, tab: str = "processed", limit: int = 50, offset: int = 0
    ) -> dict:
        """Поиск по обработанным файлам или исходникам."""
        return self.get(
            "/api/search", q=query, tab=tab, limit=limit, offset=offset
        )

    # ----- sources -----
    def sources(
        self,
        limit: int = 100,
        offset: int = 0,
        sort: str = "name",
        folder: str | None = None,
    ) -> dict:
        """Список исходников, сгруппированных по пути."""
        params = {"limit": limit, "offset": offset, "sort": sort}
        if folder:
            params["folder"] = folder
        return self.get("/api/sources", **params)

    def source(self, source_id: int) -> dict:
        """Детали одной версии исходника."""
        return self.get(f"/api/sources/{source_id}")

    def source_versions(self, source_id: int) -> dict:
        """Все версии файла, к которому относится source_id."""
        return self.get(f"/api/sources/{source_id}/versions")

    def source_pdf_diff_url(self, left_id: int, right_id: int) -> str:
        """Relative URL for on-demand visual PDF diff of two source versions."""
        return f"/api/sources/diff/pdf?left={int(left_id)}&right={int(right_id)}"
    def source_pdf_exists(self, source_id: int) -> bool:
        """Есть ли готовый PDF для версии исходника."""
        return bool(self.get(f"/api/sources/{source_id}/pdf-exists")["exists"])

    # ----- scans -----
    def scan_days(self, limit: int = 30, offset: int = 0) -> dict:
        """Дни, в которые выполнялись сканирования."""
        return self.get("/api/scans/days", limit=limit, offset=offset)

    def scan_day(
        self,
        day: str,
        run_limit: int = 50,
        run_offset: int = 0,
        file_limit: int = 50,
        file_offset: int = 0,
        status: str | None = None,
    ) -> dict:
        """Сводка дня и его файлы с необязательным фильтром статуса."""
        params = {
            "run_limit": run_limit,
            "run_offset": run_offset,
            "file_limit": file_limit,
            "file_offset": file_offset,
        }
        if status:
            params["status"] = status
        return self.get(f"/api/scans/days/{day}", **params)

    def scan_run(self, run_id: int, file_limit: int = 100, file_offset: int = 0) -> dict:
        """Детали запуска сканирования."""
        return self.get(
            f"/api/scans/runs/{run_id}",
            file_limit=file_limit,
            file_offset=file_offset,
        )

    def scan_file(self, file_id: int) -> dict:
        """Карточка файла сканирования."""
        return self.get(f"/api/scans/files/{file_id}")

    def scan_file_open(self, file_id: int) -> dict:
        """Что открыть в UI: PDF или исходник."""
        return self.get(f"/api/scans/files/{file_id}/open")

    def scan_file_versions(self, file_id: int) -> dict:
        """Версии исходника, связанного с файлом сканирования."""
        return self.get(f"/api/scans/files/{file_id}/versions")

    # ----- email / reports -----
    def email_processed(self, file_id: int) -> dict:
        """Письмо с PDF обработанного файла."""
        return self.post(f"/api/email/processed/{file_id}")

    def email_source(self, source_id: int) -> dict:
        """Письмо с одной версией исходника."""
        return self.post(f"/api/email/source/{source_id}")

    def email_source_all(self, source_id: int) -> dict:
        """Письмо со всеми версиями файла."""
        return self.post(f"/api/email/source/{source_id}/all")

    def report_periodic(self) -> str:
        """HTML периодического отчёта."""
        return self.get("/api/reports/periodic")["html"]

    def report_morning(self) -> str:
        """HTML утреннего отчёта."""
        return self.get("/api/reports/morning")["html"]

    def report_evening(self) -> str:
        """HTML вечернего отчёта."""
        return self.get("/api/reports/evening")["html"]

    def report_email_test(self) -> dict:
        """Ручной запуск ежедневного email-отчёта."""
        return self.post("/api/reports/email-test")

    def report_hourly_email(self) -> dict:
        """Запускает почасовой email-отчёт по настройкам в БД."""
        return self.post("/api/reports/hourly-email")

    # ----- runtime settings -----
    def app_settings(self) -> dict:
        """Действующие рабочие настройки из REST."""
        return self.get("/api/settings")

    def update_app_settings(self, payload: dict) -> dict:
        """Сохраняет рабочие настройки через REST."""
        return self.put("/api/settings", json=payload)

    def scan_decision(self) -> dict:
        """Узнаёт у REST, нужно ли сканировать и когда следующий запуск."""
        return self.get("/api/settings/scan-decision")

    def scan_status(self) -> dict:
        """Последний запуск, следующее окно и состояние воркера."""
        return self.get("/api/scans/status")

    def request_force_scan(self) -> dict:
        """Запрашивает внеочередной запуск сканирования из UI."""
        return self.post("/api/scans/force", json={})

    def clear_force_scan(self) -> dict:
        """Снимает флаг принудительного запуска после старта воркера."""
        return self.post("/api/scans/force/clear", json={})

    def email_templates(self) -> dict:
        """Шаблоны тем и тел email-отчётов."""
        return self.get("/api/email-templates")

    def update_email_templates(self, payload: dict) -> dict:
        """Сохраняет шаблоны тем и тел email-отчётов."""
        return self.put("/api/email-templates", json=payload)

    # ----- seafile / import -----
    def seafile_libraries(self) -> list:
        """Библиотеки Seafile через прокси REST."""
        return self.get("/api/seafile/libraries")["items"]

    def seafile_dir(self, repo_id: str, path: str = "/") -> list:
        """Содержимое каталога библиотеки."""
        return self.get(
            f"/api/seafile/libraries/{repo_id}/dir", path=path
        )["items"]

    def seafile_history(self, repo_id: str, path: str) -> list:
        """История изменений файла в Seafile."""
        return self.get(
            f"/api/seafile/libraries/{repo_id}/history", path=path
        )["items"]

    def import_run(self) -> dict:
        """Запускает пакетный импорт input_folder."""
        return self.post("/api/import/run")

    def import_stats(self, limit: int = 50) -> dict:
        """Последние записи журнала импорта."""
        return self.get("/api/import/stats", limit=limit)

    def webhook(self, payload) -> dict:
        """Отправляет событие Seafile в REST."""
        return self.post("/api/seafile/webhook", json=payload)
