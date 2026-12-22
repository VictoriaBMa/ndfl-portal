"""Модуль новостей (этап 2).

GET ""      — лента, сгруппированная по датам новостей; дни, когда
              проверка прошла, но новостей не было, идут с пустым
              списком (фронтент покажет «новостей нет»).
POST /add   — ручная вставка (для отладки).
POST /fetch — запустить краулер прямо сейчас (планировщик и так
              делает это ежедневно в 21:00).
"""
import asyncio
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.database import get_connection
from scraper.source import run as scraper_run

router = APIRouter()


@router.get("")
def grouped_feed():
    with get_connection() as conn:
        days = conn.execute(
            "SELECT day FROM news_days UNION SELECT DISTINCT news_date FROM news "
            "ORDER BY day DESC"
        ).fetchall()
        rows = conn.execute(
            "SELECT title, link, news_date, summary, docs FROM news "
            "ORDER BY news_date DESC, id ASC"
        ).fetchall()

    by_date = {}
    for r in rows:
        by_date.setdefault(r["news_date"], []).append({
            "title": r["title"],
            "link": r["link"],
            "summary": r["summary"],
            "docs": json.loads(r["docs"]),
        })
    return [{"day": d["day"], "items": by_date.get(d["day"], [])} for d in days]


class NewsItem(BaseModel):
    title: str
    link: str
    news_date: str
    summary: str


@router.post("/add")
def add_news(item: NewsItem):
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO news (title, link, news_date, summary) VALUES (?, ?, ?, ?)",
            (item.title, item.link, item.news_date, item.summary),
        )
    return {"id": cur.lastrowid}


@router.post("/fetch")
async def fetch_now():
    """Ручной запуск краулера (вне расписания 21:00)."""
    try:
        result = await asyncio.to_thread(scraper_run)
    except Exception as e:  # noqa: BLE001 — наверх отдаём понятный текст
        raise HTTPException(502, f"краулер не сработал: {e}")
    return result
