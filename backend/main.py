"""FastAPI-сервер портала «НДФЛ-помощник».

Раздаёт frontend, API трёх модулей (новости / транскрипции / чат)
и запускает ежедневный сбор новостей в 21:00 (asyncio-планировщик
внутри процесса; на VPS работает круглосуточно, локально — пока
запущен сервер).
"""
import asyncio
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import mimetypes
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import load_env
from backend.database import init_db
from backend.routers import chat, news, transcribe
from scraper.source import run as news_scraper_run

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

FETCH_HOUR = 21  # ежедневное обновление ленты в 21:00


def env_flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


async def news_scheduler():
    """Каждый день в 21:00 запускает краулер новостей."""
    while True:
        now = datetime.now()
        target = now.replace(hour=FETCH_HOUR, minute=0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        await asyncio.sleep((target - now).total_seconds())
        try:
            result = await asyncio.to_thread(news_scraper_run)
            print(f"[news] обновление {result}", flush=True)
        except Exception as e:  # noqa: BLE001 — планировщик не должен падать
            print(f"[news] ошибка обновления: {e}", file=sys.stderr, flush=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_env()  # ключи .env работают и без Docker (локальный запуск)
    init_db()
    # обновление ленты выключено по умолчанию — включается переменной
    # NEWS_SCHEDULER_ENABLED=true в .env (перед размещением на VPS)
    if env_flag("NEWS_SCHEDULER_ENABLED"):
        scheduler = asyncio.create_task(news_scheduler())
    else:
        scheduler = None
        print("[news] ежедневное обновление ОТКЛЮЧЕНО "
              "(NEWS_SCHEDULER_ENABLED != true)", flush=True)
    yield
    if scheduler:
        scheduler.cancel()


app = FastAPI(title="НДФЛ-помощник", lifespan=lifespan)

app.include_router(news.router, prefix="/api/news", tags=["news"])
app.include_router(transcribe.router, prefix="/api/transcribe", tags=["transcribe"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    # no-cache: страница всегда перечитывается с диска (иначе браузер
    # показывает устаревшую копию после изменений фронтенда)
    return FileResponse(FRONTEND_DIR / "index.html",
                        headers={"Cache-Control": "no-cache, must-revalidate"})


# Windows-реестр может не знать webp — фиксируем тип явно (иначе картинка
# отдаётся с Content-Type text/plain).
mimetypes.add_type("image/webp", ".webp")
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")
