"""Запуск ТОЛЬКО Web UI без Seafile, бота и планировщика."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from settings import settings
from database import init_db
from web_local import router as web_router
from api import router as api_router, sources_router   # ← локальный роутер
from log_setup import setup_logging

setup_logging("web")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info(f"🌐 Web UI (без Seafile): {settings.web_ui_base_url}/web/")
    logger.info(f"📁 БД: {settings.db_path}")
    yield


app = FastAPI(lifespan=lifespan, title="Seafile Bot — Web UI (Local)")
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(web_router)
app.include_router(api_router)
app.include_router(sources_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)