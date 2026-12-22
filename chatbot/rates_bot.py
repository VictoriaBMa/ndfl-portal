"""Бот 2 «Определи ставку НДФЛ» — ст. 210 и 224 НК РФ через ИИ-шлюз.

Отличие от бота 1 (ст. 217, поиск по выдержкам): здесь знания собраны
в отдельную базу ndfl_rates_kb.md (Маршрутизатор ставок, корзины А/Б/В,
нерезиденты, спецставки, словарь), а ответ формирует модель glm-5.3-flash
через ИИ-шлюз (OpenAI-совместимый /chat/completions). Запросы в шлюз —
единственное «знание» этого бота; всё остальное локально.

По заданию пользователя:
1. Чанк с фиксированной нарезкой строго по заголовкам «## » (и «### »
   внутри раздела 3), таблицы и корзины не разрезаются.
2. В контекст всегда добавляется раздел-Маршрутизатор + топ-2 релевантных
   раздела по словоформенному поиску (стеммер из local_bot).
3. temperature 0.1.
4. Системный промпт — файл «Готовый System Prompt для 2-го чат-бота»,
   найденные фрагменты подставляются в {context}.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import httpx

from backend.config import load_env
from chatbot.local_bot import _stem, STOPWORDS, SYNONYMS

BASE_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = BASE_DIR / "docs" / "2-й чат бот"
KB_PATH = DOCS_DIR / "ndfl_rates_kb.md"
PROMPT_PATH = DOCS_DIR / "Готовый System Prompt для 2-го чат-бота НДФЛ.txt"

DEFAULT_MODEL = "glm-5.3-flash"
TEMPERATURE = 0.1
LLM_TIMEOUT = 120
TOP_K = 2  # топ релевантных разделов сверх Маршрутизатора

_cache: dict = {}


def _load_kb() -> list[dict]:
    """Чанки строго по «## »; раздел 3 дополнительно по «### » (Корзины), чтобы
    каждая корзина осталась целой. Файл меняется редко — кэш на процесс."""
    if "chunks" in _cache:
        return _cache["chunks"]
    text = KB_PATH.read_text(encoding="utf-8").replace("﻿", "")
    sections = re.split(r"\n(?=## )", text)
    chunks: list[dict] = []
    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue
        title = sec.splitlines()[0]
        if title.startswith("## 3."):
            subs = re.split(r"\n(?=### )", sec)
            for sub in subs:
                sub = sub.strip()
                if not sub:
                    continue
                chunks.append({
                    "title": sub.splitlines()[0],
                    "text": sub,
                    "tokens": _tokens(sub),
                })
            continue
        chunks.append({"title": title, "text": sec, "tokens": _tokens(sec)})
    # Маршрутизатор — отдельным указателем, он всегда идёт в контекст
    router = [c for c in chunks if "Маршрутизатор" in c["title"]][0]
    _cache["chunks"] = chunks
    _cache["router"] = router
    return chunks


def _tokens(text: str) -> dict[str, int]:
    """Основы слов → число вхождений (тот же стеммер, что у бота 217)."""
    counts: dict[str, int] = {}
    for m in re.findall(r"[а-яёa-z]{2,}", text.lower()):
        stem = _stem(m)
        if stem in STOPWORDS:
            continue
        counts[stem] = counts.get(stem, 0) + 1
    return counts


def _expand(query: str) -> dict[str, float]:
    words = re.findall(r"[а-яёa-z]{2,}", query.lower())
    stems = {_stem(w) for w in words if w not in STOPWORDS}
    weights: dict[str, float] = {}
    for s in stems:
        for key, extra in SYNONYMS.items():
            if key.startswith(s[:4]) or s.startswith(key[:4]):
                for e in extra.split():
                    weights[e] = min(0.9, weights.get(e, 0.9))
        weights[s] = 1.0
    return weights


def select_chunks(question: str) -> list[dict]:
    """Маршрутизатор + топ-2 релевантных раздела (кроме самого Маршрутизатора)."""
    chunks = _load_kb()
    router = _cache["router"]
    weights = _expand(question)
    scored: list[tuple[float, int, dict]] = []
    for i, c in enumerate(chunks):
        if c is router:
            continue
        hits = [(t, w) for t, w in weights.items() if t in c["tokens"]]
        if not hits:
            continue
        score = sum(w * min(tf, 3) for t, w in hits
                    for tf in [c["tokens"].get(t, 1)])
        direct = sum(1 for t, w in hits if w >= 0.9)
        score += min(direct, 5) * 0.3
        score -= 0.0007 * len(c["text"])  # чуть штрафуем очень длинные
        scored.append((score, i, c))
    scored.sort(key=lambda p: -p[0])
    picked = [router] + [c for _, _, c in scored[:TOP_K]]
    return picked


def load_system_prompt(context: str) -> str:
    """Системный промпт из файла пользователя с подстановкой {context}."""
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.replace("{context}", context)


async def ask_rates(question: str) -> dict:
    """Полный цикл бота-2: ретривер → промпт → шлюз → ответ."""
    picked = select_chunks(question)
    context = "\n\n---\n\n".join(c["text"].strip() for c in picked)
    system_prompt = load_system_prompt(context)

    load_env()
    base = os.getenv("GLM_API_BASE", "").rstrip("/")
    key = os.getenv("GLM_API_KEY", "")
    model = os.getenv("GLM_MODEL", DEFAULT_MODEL)
    if not (base and key):
        return {
            "answer": (
                "⚠️ Бот-2 работает на модели glm-5.3-flash через ИИ-шлюз, "
                "но ключ не настроен. Заполните в файле .env проекта:\n"
                "GLM_API_BASE=https://… (адрес шлюза Beget, OpenAI-совместимый)\n"
                "GLM_API_KEY=…ваш ключ\n"
                "и перезапустите сервер (start.bat)."
            ),
            "chunks": [],
        }

    try:
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
            resp = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": question},
                    ],
                    "temperature": TEMPERATURE,
                },
            )
            resp.raise_for_status()
            answer = resp.json()["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, ValueError, KeyError, OSError) as e:
        return {
            "answer": f"Шлюз временно недоступен: {e}. Попробуйте ещё раз.",
            "chunks": [],
        }

    return {
        "answer": answer,
        "chunks": [c["title"] for c in picked],
    }
