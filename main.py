import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from aiogram import Bot, Dispatcher
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from settings import settings
from database import (init_db, add_processed_file, add_deleted_file,
                      add_source_file, next_version_num, get_file_created_at)
from bot_handlers import router as bot_router
from web_ui import router as web_router
from api import router as api_router, sources_router
from reports import (send_periodic_report, send_daily_report,
                     send_daily_email_report)
from converter import convert_to_pdf
from seafile_client import download_file
from test_converter import run_test_conversion, get_test_stats

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger(__name__)

bot = Bot(token=settings.bot_token)
dp = Dispatcher()
dp.include_router(bot_router)
scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()

    scheduler.add_job(send_periodic_report, "interval",
                      minutes=settings.periodic_report_interval_minutes, args=[bot])
    scheduler.add_job(send_daily_report, "cron",
                      hour=settings.morning_report_hour,
                      minute=settings.morning_report_minute, args=[bot, True])
    scheduler.add_job(send_daily_report, "cron",
                      hour=settings.evening_report_hour,
                      minute=settings.evening_report_minute, args=[bot, False])
    scheduler.add_job(send_daily_email_report, "cron",
                      hour=settings.evening_report_hour,
                      minute=settings.evening_report_minute + 1)
    scheduler.start()

    polling_task = asyncio.create_task(dp.start_polling(bot))
    logger.info("✅ Приложение запущено")

    yield

    polling_task.cancel()
    scheduler.shutdown()
    await bot.session.close()


app = FastAPI(lifespan=lifespan)

# Static для Web UI
app.mount("/static", StaticFiles(directory="static"), name="static")

# Web UI
if settings.web_ui_enabled:
    app.include_router(web_router)
    app.include_router(api_router)
    app.include_router(sources_router)
    logger.info(f"🌐 Web UI: {settings.web_ui_base_url}/web/")


# ---------- Webhook Seafile ----------
@app.post("/seafile-webhook")
async def seafile_webhook(request: Request):
    try:
        data = await request.json()
        logger.info(f"Webhook: {data}")
        events = data if isinstance(data, list) else [data]

        for event in events:
            repo_id = event.get("repo_id")
            path = event.get("path", "")
            op = event.get("op") or event.get("operation")
            commit_id = event.get("commit_id")

            if not path or not repo_id:
                continue

            ext = os.path.splitext(path)[1].lower()
            file_name = os.path.basename(path)

            if ext not in settings.allowed_extensions:
                continue

            if op in ("add", "edit"):
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                local_name = f"{ts}_{file_name}"
                local_path = settings.download_dir / local_name

                if not download_file(repo_id, path, local_path, commit_id):
                    continue

                final_path = local_path
                if ext in settings.convert_extensions:
                    pdf_path = settings.download_dir / f"{ts}_{os.path.splitext(file_name)[0]}.pdf"
                    if convert_to_pdf(local_path, pdf_path):
                        final_path = pdf_path

                # Сохраняем исходник (Word/Excel) с версией
                if ext in settings.source_extensions:
                    version_num = next_version_num(repo_id, path)
                    add_source_file(
                        original_name=file_name,
                        file_ext=ext,
                        path_in_seafile=path,
                        repo_id=repo_id,
                        commit_id=commit_id or "",
                        version_num=version_num,
                        local_path=local_path,
                        file_size=os.path.getsize(local_path),
                        file_created_at=get_file_created_at(local_path),
                    )

                add_processed_file(
                    file_name=final_path.name,
                    original_name=file_name,
                    path_in_seafile=path,
                    local_path=final_path,
                    repo_id=repo_id,
                    action=op,
                    file_created_at=get_file_created_at(final_path),
                )

            elif op == "delete":
                add_deleted_file(file_name, path)

        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        raise HTTPException(500, str(e))


# ---------- Тестовые эндпоинты (опционально) ----------
if settings.enable_test_endpoints:
    from fastapi import APIRouter
    test_router = APIRouter(prefix="/test", tags=["test"])

    @test_router.post("/convert")
    async def test_convert():
        return {"status": "ok", "stats": run_test_conversion()}

    @test_router.get("/stats")
    async def test_stats():
        rows = get_test_stats()
        return {"count": len(rows), "items": [dict(r) for r in rows]}

    app.include_router(test_router)
    logger.warning("⚠️ Тестовые эндпоинты /test/* ВКЛЮЧЕНЫ")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)