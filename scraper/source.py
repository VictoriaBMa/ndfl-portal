"""Краулер новостей КонсультантПлюс (legalnews) — этап 2.

Что делает один запуск:
1. Обходит страницы https://www.consultant.ru/legalnews/ (по умолчанию
   до 3 страниц — этого хватает, чтобы покрыть последние сутки).
2. Отбирает новости про НДФЛ и зарплату (проверяется заголовок,
   краткое описание со списка и полный текст страницы новости).
3. Готовит описание «кратко, но по всей сути»: если в .env задан
   ИИ-шлюз (GLM_API_BASE + GLM_API_KEY) — пересказ полного текста
   силой модели, разные темы — разными абзацами; без ключа —
   локальная сборка абзацев с обрезкой «рекламных» хвостов
   («Подробнее в обзоре…»).
4. Пишет в SQLite (дубликаты отсеиваются по ссылке) и ставит отметку
   «проверено сегодня» — день без новостей покажется строкой
   «новостей нет».

Ссылки на нормативные акты не собираем: страницы актов КонсультантПлюс
по прямым ссылкам отдаются только с авторизацией, поэтому на
публичном портале они не работали. Работает синхронно: запускается
планировщиком в фоне (21:00 ежедневно) или вручную через
POST /api/news/fetch.
"""
import os
import re
from datetime import date, timedelta
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from backend.config import load_env
from backend.database import get_connection

BASE = "https://www.consultant.ru"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    )
}

# НДФЛ и зарплата; список можно расширять без правки остального кода
KEYWORDS = (
    "ндфл",
    "налог на доходы",
    "зарплат",
    "заработн",
    "оплата труда",
    "минимальный размер оплаты труда",
    "мрот",
)

MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}


def parse_date_label(label: str) -> str:
    """«Сегодня» / «Вчера» / «15 декабря» → ISO-дата."""
    label = label.strip().lower()
    today = date.today()
    if "сегодня" in label:
        return today.isoformat()
    if "вчера" in label:
        return (today - timedelta(days=1)).isoformat()
    m = re.match(r"(\d{1,2})\s+(\w+)", label)
    if m:
        day, month = int(m.group(1)), MONTHS.get(m.group(2))
        if month:
            dt = date(today.year, month, day)
            if (dt - today).days > 30:  # граница года: «31 декабря» в январе
                dt = date(today.year - 1, month, day)
            return dt.isoformat()
    return today.isoformat()


def parse_list(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for el in soup.select("div.listing-news__item"):
        a = el.select_one("a.listing-news__item-title")
        if not a:
            continue
        desc_el = el.select_one("span.listing-news__item-description")
        date_el = el.select_one("div.listing-news__item-date")
        items.append({
            "href": a["href"],
            "title": a.get_text(" ", strip=True),
            "date": parse_date_label(date_el.get_text()) if date_el else date.today().isoformat(),
            "description": desc_el.get_text(" ", strip=True) if desc_el else "",
        })
    return items


def parse_item(html: str) -> dict:
    """Страница новости: заголовок, первый абзац, полный текст."""
    soup = BeautifulSoup(html, "html.parser")
    title_el = soup.select_one("h1.news-page__title")
    container = soup.select_one("div.news-page__content") or soup.select_one("div.news-page__text")

    paragraphs = []
    if container:
        paragraphs = [p.get_text(" ", strip=True) for p in container.find_all("p")]
    paragraphs = [t for t in paragraphs if t]

    return {
        "title": title_el.get_text(" ", strip=True) if title_el else "",
        "paragraphs": paragraphs,
        "summary": paragraphs[0] if paragraphs else "",   # запасная строка
        "body": " ".join(paragraphs),
    }


def _item_matches(item: dict, page: dict) -> bool:
    """НДФЛ/зарплата в заголовке, описании или полном тексте новости."""
    probe = " ".join([
        item.get("title", ""), item.get("description", ""),
        page.get("title", ""), page.get("body", ""),
    ]).lower()
    return any(k in probe for k in KEYWORDS)


# ---------- описание новости: кратко, но по всей сути ----------

SUMMARY_LIMIT = 800       # целевой потолок описания без ИИ, знаков
LLM_INPUT_LIMIT = 16000   # сколько текста новости отдаём модели

_TAIL_NOISE = re.compile(
    "(?:(?:Подробнее|Читайте|Об этих и других|О позициях|об этих и других)[^.!?\n]*"
    "(?:в(?:\\s+нашем)?\\s+обзоре|в обзоре|расскажем\\s+в\\s+обзоре)\\s*[.]?"
    "|[^.!?\n]*поможет\\s+(?:наш|этот)\\s+[^.!?\n]*\\s*[.]?"
    "|(?:Наши\\s+специалисты|Подготовились?)\\s+[^.!?\n]*"
    "(?:подготовили|календарь|обзор)[^.!?\n]*[.]?)",
    re.IGNORECASE,
)
_SOURCE_NOISE = re.compile(r"^(?:Источник|Документы?)\s*[:.]", re.IGNORECASE)


def _build_summary_local(paragraphs: list[str]) -> str:
    """Без ИИ: каждая тема новости — отдельный абзац, срезаем хвосты-заманухи."""
    blocks = []
    for p in paragraphs:
        if _SOURCE_NOISE.match(p):
            continue
        if len(p) < 60 and not re.search(r"\d", p):
            continue  # огрызки-переходы («Подробнее», «Источник»)
        p = _TAIL_NOISE.sub("", p).strip(" -–—;")
        if not p:
            continue
        # огрызок (продолжение мысли предыдущего абзаца) прилипаем к прошлому
        if blocks and len(p) < 40:
            blocks[-1] += " " + p
            continue
        blocks.append(p)

    # потолок суммарного объёма: обрезаем на границе предложения
    total = 0
    kept = []
    for b in blocks:
        if total + len(b) > SUMMARY_LIMIT and total >= SUMMARY_LIMIT * 0.5:
            break
        if total + len(b) > SUMMARY_LIMIT:
            room = SUMMARY_LIMIT - total
            cut = b[:room]
            end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
            if end > room * 0.5:
                b = cut[: end + 1]
            else:
                b = cut.rstrip(" ,;:-") + " …"
            kept.append(b)
            total = SUMMARY_LIMIT
            break
        kept.append(b)
        total += len(b)
    if total > SUMMARY_LIMIT:
        last = kept[-1].rstrip(" ,;:-") + " …"
        kept[-1] = last
    return "\n\n".join(kept)


_SUMMARY_SYSTEM_PROMPT = (
    "Ты редактор налогового портала. Перескажи текст новости кратко на "
    "русском (до ~4 абзацев), отразив суть ВСЕХ изменений из текста. "
    "Разные темы — разные абзацы; абзацы раздели пустой строкой. "
    "Конкретика важнее обобщений: даты, ставки, размеры, номера законов. "
    "Без упоминаний «в обзоре», без ссылок, без вступлений — только суть."
)


def _build_summary_llm(body: str) -> str | None:
    """Пересказ через ИИ-шлюз; None — если шлюз не настроен или недоступен."""
    load_env()
    base = os.getenv("GLM_API_BASE", "").rstrip("/")
    key = os.getenv("GLM_API_KEY", "")
    if not (base and key):
        return None
    try:
        resp = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": os.getenv("GLM_MODEL", "glm-5.3-flash"),
                "messages": [
                    {"role": "system", "content": _SUMMARY_SYSTEM_PROMPT},
                    {"role": "user", "content": body[:LLM_INPUT_LIMIT]},
                ],
                "temperature": 0.2,
            },
            timeout=120,
        )
        resp.raise_for_status()
        answer = resp.json()["choices"][0]["message"]["content"].strip()
        return answer or None
    except Exception as e:  # noqa: BLE001 — без ИИ работаем локальным вариантом
        print(f"[news] ИИ-пересказ недоступен ({e}); использую локальный", flush=True)
        return None


def build_summary(paragraphs: list[str], body: str) -> str:
    """Идея: сначала ИИ-пересказ всей сути, иначе локальная сборка абзацев."""
    return _build_summary_llm(body) or _build_summary_local(paragraphs)


def run(pages: int = 3, lookback_days: int = 7) -> dict:
    """Один запуск краулера: список → фильтр → страницы новостей → БД."""
    today = date.today().isoformat()
    stop_before = (date.today() - timedelta(days=lookback_days)).isoformat()

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        candidates = []
        for page_num in range(1, pages + 1):
            resp = client.get(f"{BASE}/legalnews/", params={"page": page_num})
            resp.raise_for_status()
            items = parse_list(resp.text)
            if not items:
                break
            candidates.extend(items)
            oldest = min(i["date"] for i in items)
            if oldest < stop_before:
                break  # дальше на страницах идут более старые новости

        stored, skipped = 0, 0
        with get_connection() as conn:
            conn.execute("INSERT OR IGNORE INTO news_days (day) VALUES (?)", (today,))
            for item in candidates:
                # быстрый фильтр по заголовку/описанию со списка
                probe = (item["title"] + " " + item["description"]).lower()
                if not any(k in probe for k in KEYWORDS):
                    skipped += 1
                    continue
                # подтверждение по полному тексту страницы новости
                full_url = urljoin(BASE, item["href"])
                resp = client.get(full_url)
                resp.raise_for_status()
                page = parse_item(resp.text)
                if not _item_matches(item, page):
                    skipped += 1
                    continue

                title = page["title"] or item["title"]
                summary = (
                    build_summary(page["paragraphs"], page["body"])
                    or item["description"]
                )
                conn.execute(
                    "INSERT INTO news (title, link, news_date, summary, docs) "
                    "VALUES (?, ?, ?, ?, '[]') "
                    "ON CONFLICT(link) DO UPDATE SET title = excluded.title, "
                    "summary = excluded.summary",
                    (title, full_url, item["date"], summary),
                )
                stored += 1

    return {"stored": stored, "skipped": skipped, "checked": today}
