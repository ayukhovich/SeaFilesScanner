# Seafile Bot — Telegram + Flet Web UI + REST core

Приложение конвертирует `.doc/.docx/.xls/.xlsx` и изображения (`.jpg/.jpeg/.png/.bmp/.gif/.tif/.tiff/.webp`) из Seafile в PDF, хранит версии исходников и отправляет отчёты в Telegram и на email.

## Архитектура

- `core/` — SQLAlchemy-модели, запросы к SQLite и сервисы: конвертация, Seafile, storage, email, отчёты, импорт, webhook.
- `rest/` — Flask REST core. Только он обращается к SQLite, файлам, Seafile и email.
- `clients/rest_client.py` — общий HTTP-клиент для бота, web UI и scan worker.
- `bot/` — Telegram-бот на aiogram; данные получает только через REST.
- `web/` — Flet web UI; данные получает только через REST.
- `scan/` — удалённый scan worker: конвертирует локальные файлы и загружает результат в REST.
- `scheduler.py` — периодические, утренние и вечерние отчёты.

Бот, web UI и scan worker не должны импортировать `core.db`, `core.repo` или сервисы напрямую. Для новых операций добавляйте REST endpoint и метод в `RESTClient`.

## Настройки

Все настройки хранятся в `config.yaml`. Шаблон — `config.example.yaml`.

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml
```

Заполните в `config.yaml`:

- `seafile.url` и `seafile.token` либо `seafile.username` + `seafile.password`;
- `telegram.bot_token`;
- `rest.token` — общий секрет для REST core, бота, web UI и scan worker;
- `web.user` / `web.password` — вход в Flet UI;
- опционально `rest.user` / `rest.password` — логин в REST API (если пусто, используются `web.user` / `web.password`);
- `paths.input_folder`, `paths.download_dir`, `paths.db_path`, `paths.log_dir`;
- `docker.*` — каталоги на хосте и внутри контейнеров.

Проверка и генерация `.env` для Docker:

```bash
python config_tool.py check
python config_tool.py env --output .env
```

`config.yaml` содержит секреты: не коммитьте его и не добавляйте в Docker-образ. Для Docker используйте сгенерированный `.env`.

Сгенерировать токен:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Запуск без Docker

Все команды выполняются из корня репозитория.

```bash
# Только REST core: http://rest.host:rest.port
python run_rest.py

# Полное приложение: REST core + Telegram-бот + планировщик (без Flet UI)
python main.py

# Только Telegram-бот; REST core уже должен быть запущен
python run_bot_only.py

# Только Flet web UI: http://web.host:web.port
python run_web_only.py

# Удалённый scan: один проход или цикл
python run_scan_once.py
python run_scan_loop.py
```

Web UI открывается в корне `http://web.host:web.port/` и сначала показывает экран входа с `web.user` / `web.password`. REST core слушает `rest.host:rest.port`. Бот, web UI и scan worker ходят в `rest.url` с токеном `rest.token`.

### Импорт и конвертация

```bash
python run_import_once.py          # один проход по INPUT_FOLDER
python run_import_loop.py          # повторять каждые scan.interval_minutes

python test_run.py --check         # настройки и LibreOffice
python test_run.py                 # конвертация INPUT_FOLDER -> DOWNLOAD_DIR
python test_run.py --stats         # последние результаты
python test_run.py --input PATH --output PATH
python test_run.py --reset         # удаляет bot.db* и файлы в DOWNLOAD_DIR (осторожно)
```

### Удалённый scan

Scan worker читает `paths.input_folder` на своей машине, конвертирует файлы локально и отправляет PDF, исходник при изменении и метаданные в REST:

- `POST /api/scan/runs` — начать проход (`total` нужен для прогресса в `/api/scans/status`);
- `POST /api/scan/check` — проверить, изменился ли файл;
- `POST /api/scan/submit` — загрузить результат;
- `POST /api/scan/runs/<id>/heartbeat` — продлить активный проход (защита от зависания);
- `POST /api/scan/runs/<id>/finish` — завершить проход.

Настройте на worker тот же `rest.token`, а `rest.url` укажите доступным адресом сервера, например `http://192.168.1.10:8001`. При запуске REST без Docker задайте на сервере `rest.host: 0.0.0.0` (или IP интерфейса) и откройте порт. Размер загрузки ограничен `scan.max_upload_mb`, HTTP-таймаут worker — `scan.upload_timeout_sec`. SQLite и файлы БД остаются только на сервере REST.

## Docker

### Всё на одной машине

```bash
python config_tool.py env --output .env
docker compose up -d --build
docker compose down
```

Сервисы:

- `rest-api` — Flask REST core, хост-порт `${REST_HOST_PORT}`;
- `initial-import` — однократный импорт;
- `incremental-import` — импорт по расписанию;
- `telegram-bot` — бот через REST;
- `web-ui` — Flet UI, хост-порт `${WEB_UI_PORT}`.

Compose использует внутренние порты `REST_API_PORT`/`API_PORT` и `REST_API_URL=http://rest-api:${REST_API_PORT}`. Хостовые каталоги задаются через `DOCKER_INPUT_DIR`, `DOCKER_DOWNLOAD_DIR`, `DOCKER_DB_DIR`, `DOCKER_LOGS_DIR`.

### REST+БД на сервере, scan/bot/web на worker

На сервере:

```bash
# Windows
docker_start_rest.cmd
# Linux/macOS
./docker_start_rest.sh
```

На worker в `config.yaml` укажите `rest.url` сервера и тот же `rest.token`. Для worker задайте собственные `paths.input_folder`, `paths.download_dir` и соответствующие `docker.input_dir`/`docker.output_dir` — это локальные каталоги машины worker, а не сервера. Затем:

```bash
# scan один раз
docker_start_scan_once.cmd    # или ./docker_start_scan_once.sh
# scan по расписанию
docker_start_scan.cmd         # или ./docker_start_scan.sh
# бот и web UI
docker_start_worker.cmd       # или ./docker_start_worker.sh
```

Отдельные скрипты: `docker_start_bot.cmd`, `docker_start_web.cmd`, `docker_start_scan.cmd`, `docker_start_scan_once.cmd`, `docker_start_rest.cmd`, `docker_start_all.cmd`, `docker_stop_all.cmd`. Для Linux/macOS есть те же имена с `.sh`.

Все скрипты перед запуском выполняют `python config_tool.py env --output .env`. Для Linux/macOS при необходимости: `chmod +x docker_*.sh`.

## REST API

Все API-запросы, кроме логина и документации, требуют токен:

```text
Authorization: Bearer <REST_API_TOKEN>
```

Либо заголовок `X-API-Token`. Для GET и ссылок на скачивание можно передавать `?token=<REST_API_TOKEN>`.

Вместо статического токена можно получить сессионный:

```bash
curl -X POST http://127.0.0.1:8001/api/auth/login \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"admin\",\"password\":\"changeme\"}"
```

Ответ содержит `access_token`; передавайте его как `Authorization: Bearer <access_token>`. Время жизни задаётся `rest.session_ttl_minutes` (по умолчанию 480 минут), сессии хранятся в памяти и теряются при перезапуске. `POST /api/auth/logout` отзывает сессионный токен, `GET /api/auth/me` проверяет токен.

Swagger UI: `http://rest.host:rest.port/docs`, OpenAPI JSON: `/openapi.json`. Оба адреса публичные.

Основные группы:

- `/api/health`, `/api/stats`, `/api/processed`, `/api/deleted`, `/api/search`;
- `/api/sources`, `/api/sources/<id>/versions`, `/api/sources/<id>/download`;
- `/api/scans/days`, `/api/scans/runs/<id>`, `/api/scans/files/<id>`;
- `/api/scan/runs`, `/api/scan/runs/<id>/heartbeat`, `/api/scan/check`, `/api/scan/submit`;
- `/api/email/*`, `/api/reports/*`, `/api/seafile/*`, `/api/import/*`;
- `POST /api/seafile/webhook`.

## Примечания

- `config.yaml` загружается в `settings.py`; значения из него имеют приоритет над `.env`. Путь можно переопределить через `APP_CONFIG_FILE`.
- `INPUT_FOLDER` — каталог исходников; `DOWNLOAD_DIR` — PDF и версии файлов.
- SQLite работает в WAL-режиме. Схема создаётся и мигрируется автоматически в `core.db.init_db()`.
- `config.yaml`, `.env`, `bot.db` и `.seafile_token_cache` содержат реальные данные; не коммитьте и не выводите их содержимое.
- LibreOffice можно проверить командой `python test_run.py --check`.
