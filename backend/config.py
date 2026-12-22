"""Мини-загрузчик .env: чтобы ключи работали и вне Docker (uvicorn напрямую).

Docker подставляет env_file сам; при локальном запуске читаю файл
.env из корня проекта (ключи не логируем и не коммитим).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env(path: Path | None = None) -> None:
    path = path or (BASE_DIR / ".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())
