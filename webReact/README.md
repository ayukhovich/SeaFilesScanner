# webReact

Дополнительный web-модуль на связке **React + TypeScript + PrimeReact + Python service**.

Принцип работы: `React (PrimeReact UI) <-> Python service (BFF/proxy) <-> REST core`.
Существующий Flet web (`web/`) не изменяется.

## Что внутри

- `service/` — Flask BFF: сессия браузера (логин через учётные данные из `rest.user/rest.password` или fallback `web.user/web.password`), проксирование `/api/*` в REST core с сервисным `rest.token`, streaming бинарных ответов/PDF/diff.
  - Логируются все обращения от React: `REACT -> BFF ...` (до обработки) и `BFF -> REACT ... status/duration` (после ответа), query-параметр `token` редактируется.
- `frontend/` — React + Vite + TypeScript + PrimeReact SPA.
  - API-вызовы выполняются через клиент, сгенерированный **Orval** (`src/generated/*`) с кастомным mutator (`src/api/mutator.ts`: Bearer token, JSON/blob обработка, ошибки).
  - Прямые ссылки на скачивание/PDF/diff используют `authUrl(...)` (проксируемые BFF URL с `?token=` для браузерных открытий).
- `generate-openapi.py` — генерация `webReact/openapi.json` из `rest.openapi.build_openapi_spec()` (+ стабильные `operationId` и `/api/sources/diff/pdf`).
- `generate-api.cmd` / `generate-api.sh` — перегенерация OpenAPI + Orval клиента.

## Запуск

1. Поднять REST core (`python run_rest.py` или docker rest-api), убедиться что `rest.url`, `rest.token` и учётные данные настроены в `config.yaml`.
2. Python service (из корня репозитория, чтобы были доступны `settings`, `clients`, окружение проекта):

```bash
python webReact/run_service.py
```

По умолчанию: `http://0.0.0.0:8090` (лог в `logs/...webreact...`).

3. Frontend:

```bash
cd webReact/frontend
npm install
npm run dev
```

Vite dev server (по умолчанию `http://localhost:5173`) проксирует `/api` на `http://localhost:8090` (см. `vite.config.ts`).

Production: `npm run build` (выполнит `tsc -b` и `vite build`), артефакты в `frontend/dist`.

### Готовые скрипты запуска

- Локально (REST core уже запущен, нужны Python и Node.js/npm): `webReact_start_local.cmd` (Windows) или `./webReact_start_local.sh` (Linux/macOS). При отсутствии `node_modules` выполняется `npm install`, затем поднимаются BFF (8090) и Vite (5173). В `.cmd` открываются два окна, в `.sh` BFF останавливается по Ctrl+C.
- В Docker: `docker_start_webreact.cmd` / `./docker_start_webreact.sh` перегенерируют `.env` и поднимают сервис `webreact` из `docker-compose.webreact.yml`. Образ собирается из `webReact/Dockerfile`: Node собирает SPA, Python запускает BFF. Приложение доступно на `http://localhost:8090`.

Docker-сервис подключается к REST по `REST_API_URL=http://rest-api:${REST_API_PORT:-8001}`. Если REST работает на хосте, переопределите адрес через переменную окружения `WEBREACT_REST_URL` (например, `http://host.docker.internal:8001`). Хост-порт задаётся переменной `WEBREACT_PORT` (по умолчанию 8090). BFF раздаёт собранный `frontend/dist` с fallback на `index.html` для deep links SPA.

## Перегенерация Orval-клиента


После изменений REST API/OpenAPI:

```bash
# Windows
webReact\generate-api.cmd

# Linux/macOS
./webReact/generate-api.sh
```

Скрипты: генерируют `webReact/openapi.json` из Python REST spec, затем запускают `orval --config orval.config.mjs` во `frontend/` (через `npx`, при необходимости установит Orval в кэш/использует доступный). Для стабильной локальной работы можно один раз выполнить `npm install` в `webReact/frontend`.

## Примечания

- Браузер не обращается к REST core напрямую; сервисный REST токен хранится только в Python service.
- Модуль использует существующие REST endpoints; доступ к БД/файлам/Seafile/email только через REST core.
- Файлы `frontend/` должны быть в UTF-8 **без BOM**: Vite разбирает `package.json` через `JSON.parse`, и BOM ломает `npm run build` (`Unexpected token '\ufeff'`).

- Текущий UI покрывает основные сценарии: логин, статистика, исходники/версии/visual PDF diff, сканирования по дням, отчёты, журнал почты и Telegram-бот (журнал действий + подписчики); при необходимости можно расширить до полного паритета с Flet.
- Раздел «Telegram-бот» читает `GET /api/logs/bot` и `GET /api/tg-users` через `src/api/tgBot.ts`; бот пишет события в `bot_log` только через REST (`POST /api/logs/bot`).
