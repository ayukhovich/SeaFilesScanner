# AGENTS.md

Python Telegram bot + FastAPI web app + Seafile webhook: converts `.doc/.docx/.xls/.xlsx` to PDF, versions sources, and sends reports. No git repo, no automated tests, no lint/typecheck config.

## Run (from repo root; all paths are CWD-relative)
- Full app (Seafile webhook + bot polling + scheduler + Web UI): `python main.py`
- Web UI only, reads SQLite/disk, no Seafile: `python run_web_only.py` → `/web/`
- Telegram bot only, reads SQLite/disk: `python run_bot_only.py`
- Conversion CLI: `python test_run.py --check` (settings + LibreOffice), `python test_run.py` (convert `INPUT_FOLDER` → `DOWNLOAD_DIR`), `--stats`, `--reset`, `--input PATH`, `--output PATH`
- Windows port diagnostics: `.\whois_port.cmd [port]` (default 8000)

## Two parallel stacks — do not mix
- Full/Seafile: `main.py` → `bot_handlers.py`, `web_ui.py`, `seafile_client.py`, `seafile_auth.py`.
- Local/offline: `run_bot_only.py` / `run_web_only.py` → `bot_handlers_local.py`, `web_local.py`; only SQLite + files, never Seafile.
- Local routers/templates assume no Seafile; `web_ui.py` pages call Seafile APIs.

## Gotchas
- `test_converter.py` is production conversion logic imported by `main.py`/`test_run.py`, not a test suite. There are no automated tests.
- `settings.py` instantiates `Settings()` at import and raises unless `SEAFILE_TOKEN` or `SEAFILE_USERNAME`+`SEAFILE_PASSWORD` or the token cache exists. Any import of `settings` requires `.env`.
- `.env` is loaded with `override=True`, so it beats OS env vars. Change `.env`, not `os.environ`, to change settings.
- Source dir env var is `INPUT_FOLDER` (maps to `settings.input_folder`). `TEST_INPUT_DIR` in `.env.example`/`.env` is ignored (`extra="ignore"`).
- `templates/`, `static/`, `downloads/`, `test_input/`, and `bot.db` are relative to CWD; always run from repo root.
- LibreOffice (`LIBREOFFICE_BIN`) is required for Excel/PPT and as Word fallback; Word first tries `docx2pdf`. Binary is auto-detected if missing; verify with `python test_run.py --check`.
- SQLite is WAL mode (`bot.db`, `bot.db-wal`, `bot.db-shm`). `init_db()` in `database.py` creates schema and runs idempotent `_ensure_column` migrations; no separate migration tool.
- Test conversion keys rows as `/test/<relative path>` with repo_id `test-repo`: unchanged SHA-256 is skipped; changed files produce `stem_vN.ext` plus a timestamped PDF.
- `.env` and `bot.db*` contain real credentials/data. Never print or commit them.

## Flow
- `POST /seafile-webhook` (`main.py:71`) handles add/edit/delete: downloads, converts, records `processed_files` + versioned `source_files`.
- Scheduler jobs (periodic/morning/evening Telegram + daily email) are wired in `main.py` lifespan; report builders live in `reports.py`.
- Web UI uses HTTP Basic auth from `WEB_UI_USER` / `WEB_UI_PASSWORD`.
- Local machine uses Python 3.14 with globally installed deps and no venv; README's `python3.11`/venv steps are stale.
