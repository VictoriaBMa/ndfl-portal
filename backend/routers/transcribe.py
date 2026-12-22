"""Модуль транскрибации (этап 4).

Сейчас: просмотр inbox/ и статусов из БД. POST /process — заглушка,
реальный конвейер ffmpeg + faster-whisper появится на этапе 4
(отдельный контейнер transcriber, очередь с параллелизмом 1).
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from pathlib import Path

from backend.database import get_connection, TRANSCRIPTS_DIR

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent
INBOX_DIR = BASE_DIR / "inbox"

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wav", ".mp3", ".m4a", ".flac"}


@router.get("/inbox")
def list_inbox():
    files = [
        f.name for f in sorted(INBOX_DIR.iterdir())
        if f.is_file() and f.suffix.lower() in VIDEO_EXTS
    ] if INBOX_DIR.exists() else []
    return {"inbox": files}


@router.get("")
def list_transcriptions():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, filename, status, transcript_path, error, updated_at "
            "FROM transcriptions ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/text/{transcription_id}")
def get_transcript_text(transcription_id: int):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT transcript_path FROM transcriptions WHERE id = ?",
            (transcription_id,),
        ).fetchone()
    if not row or not row["transcript_path"]:
        raise HTTPException(404, "транскрипт не найден")
    path = TRANSCRIPTS_DIR / Path(row["transcript_path"]).name
    if not path.exists():
        raise HTTPException(404, "файл транскрипта отсутствует на диске")
    return {"filename": path.name, "text": path.read_text(encoding="utf-8")}


class ProcessRequest(BaseModel):
    filename: str


@router.post("/process")
def process(request: ProcessRequest):
    """Заглушка этапа 4: конвейер ffmpeg + faster-whisper."""
    path = INBOX_DIR / request.filename
    if not path.exists() or path.suffix.lower() not in VIDEO_EXTS:
        raise HTTPException(404, "файл не найден в inbox/ или не является медиа")
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO transcriptions (filename, status) VALUES (?, 'queued') "
            "ON CONFLICT(filename) DO UPDATE SET status = 'queued', error = NULL, "
            "updated_at = datetime('now')",
            (request.filename,),
        )
    return {
        "id": cur.lastrowid,
        "status": "queued",
        "note": "Каркас (этап 1). Реальная обработка появится на этапе 4.",
    }
