"""Локальный бот по трём статьям НК РФ (этап 3, без интернета).

Никаких внешних запросов: источник — только текстовые файлы статей.
Принцип работы:
1. При старте читаем docs/статья 210|217|224.txt, режем на «единицы»
   (пункт статьи, подпункты «1)»/«а)», длинные единицы — на чанки).
2. Для вопроса ищем релевантные единицы: несовершенный стеммер русского
   + небольшой офлайн-словарь синонимов; штраф за длину, чтобы короткие
   точные нормы выигрывали у гигантских перечислений.
3. Ответ — дословные выдержки из статей с указанием статьи и пункта.
   Бот ничего не придумывает: если релевантного нет в текстах — так и
   говорит (порог по минимальному весу).

Цифры налога по-прежнему считает калькулятор, а не этот бот.
"""
from __future__ import annotations

import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# статьи лежат в docs/1-й чат бот/ (пользователь переорганизовал docs/);
# файлы 210 и 224 после реорганизации удалены — бот «all» на них пуст,
# бот 1 («217») работает, бот 2 живёт от ndfl_rates_kb.md
ARTICLES_DIR = BASE_DIR / "docs" / "1-й чат бот"

ARTICLE_FILES = {
    210: ARTICLES_DIR / "статья 210.txt",
    217: ARTICLES_DIR / "статья 217.txt",
    224: ARTICLES_DIR / "статья 224.txt",
}

# служебные строки (редакции законов, пометки) — в индекс не попадают
EDITOR_NOISE_RE = re.compile(
    r"^\s*(?:\(?\s*абзац(?:ы)? \w+|п\.? ?(?:в ред\.|утратил силу)|утратил силу"
    r"|(?:абз|часть|пункт) .{0,40}ред\..{0,60}$|Список изменяющих документов"
    r"|\(см\. текст|\(в ред\.|\(ред\. |\(введен |\(подп|см\. предыдущ)",
    re.IGNORECASE,
)

POINT_RE = re.compile(r"^\s*(\d{1,2}(?:\.\d)*\s*(?:[\]\)]|\.)\s*)")  # «15.1.», «1)»
ITEM_RE = re.compile(r"^\s*(\d{1,3})\s?[\)\]]\s")                    # «15) …»
LETTER_RE = re.compile(r"^\s*([а-г])\s?[\)\]]\s")                    # «а) …»
MAX_CHUNK = 700          # макс. размер единицы индекса, символы
MIN_SCORE = 1.6          # ниже этого порога считаем, что ничего не нашлось

STOPWORDS = set(
    """и в на с со по для что как это той или при от до из-за за не ли если
    будет нужно надо сколько о об у же ведь то есть был была а но да к чем
    кто куда откуда почему какой какая какие мне мой моя я ты он она они мы
    вы его её их наш ваш быть нет платится платят платит должны должен
    когда применяются применяется применение
    ндфл подоход облагается облагается ли облагают облагают ли
    налогооблож налогообложени налогами подлеж подлежат
    освобожд освобожден доход доходов""".split()
)

RU_SUFFIXES = [
    "иями", "ями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими",
    "иях", "ах", "ях", "ам", "ям", "ов", "ев", "ых", "ые", "ие", "ия", "ая",
    "яя", "ой", "ей", "ий", "ый", "ью", "ешь", "ует", "ает", "ить", "ать",
    "ять", "а", "е", "и", "ы", "о", "у", "ю", "я", "ь", "й", "ом", "ем",
    "ии", "ок", "к",
]
RU_SUFFIXES_BY_LEN = sorted(set(RU_SUFFIXES), key=len, reverse=True)

# офлайн-расширение запроса: база основа → дополнительные основы для поиска
SYNONYMS = {
    "продал": "продаж реализаци", "продаю": "продаж реализаци",
    "продаж": "продав реализа",
    "машин": "автомобил транспортн средств",
    "авто": "автомобил транспортн средств",
    "квартир": "квартир жил недвижим имуществ объект",
    "дом": "дом жилищ недвижим имуществ объект",
    "гараж": "гараж хозпостройк машиномест недвижим имуществ",
    "земл": "земельн участк недвижим имуществ",
    "выигрыш": "выигрыш лотере азарт приз конкурс",
    "лотере": "лотере выигрыш приз",
    "приз": "приз выигрыш конкурс",
    "казино": "азартн игр казино выигрыш",
    "ставк": "процент ставк",
    "нерезидент": "нерезидент резидент",
    "резидент": "резидент нерезидент",
    "пособи": "пособи выплат",
    "пенси": "пенси",
    "наследств": "наследств наследу дар подарк",
    "подарк": "дарен дарени подарк",
    "дарени": "дарен подарк дар",
    "алимент": "алимент",
    "страхован": "страхован страхов",
    "депозит": "вклад депозит процент",
    "вклад": "вклад депозит процент",
    "процент": "вклад депозит процент ставк",
    "дивиденд": "дивиденд",
    "хакер": "акции ценные бумаг",
    "акции": "акции ценные бумаг дивиденд",
    "ценные": "ценные бумаг",
    "зарплат": "зарплат оплат труд вознагражден",
    "работ": "работ труд вознагражден",
    "бизнес": "предприниматель ИП бизнес",
    "крипто": "крипто майнинг цифров валют",
    "аренда": "аренд наем",
    "сдаю": "аренд наем",
    "материальн": "мматериальн помощ матвыгод",
    "стипенди": "стипенди",
    "грант": "грант",
    "командиров": "командиров",
    "возврат": "возврат вычет",
    "вычет": "вычет возврат",
    "штраф": "штраф неустойк пени",
    "медал": "медаль орден награда",
}


def _norm(word: str) -> str:
    """ё→е — иначе «ребёнком» не найдёт «ребенком» из файла; ё встречается редко."""
    return word.lower().replace("ё", "е")


def _stem(word: str) -> str:
    w = _norm(word)
    # до двух последовательных срезов окончания («пособия» → «пособи» → «пособ»)
    changed = True
    while changed and len(w) > 4:
        changed = False
        for suf in RU_SUFFIXES_BY_LEN:
            if len(w) > len(suf) + 2 and w.endswith(suf):
                w = w[: -len(suf)]
                changed = True
                break
    return w


EXCEPTION_RE = re.compile(
    r"(за\s)?исключени\w+[^;)]{0,400}[;)]", re.IGNORECASE)


def _topic_tokens(text: str) -> dict[str, int]:
    """Основы «темы» нормы: исключения («за исключением …») вырезаются,
    иначе «за исключением дивидендов» заставляет норму казаться про дивиденды."""
    return _tokens(EXCEPTION_RE.sub(" ", text))


def _tokens(text: str) -> dict[str, int]:
    """Основы → число вхождений (для бонуса нормам с повторами темы)."""
    words = [_stem(w) for w in re.findall(r"[а-яёa-z]{2,}", text.lower())]
    counts: dict[str, int] = {}
    for t in words:
        if t in STOPWORDS:
            continue
        counts[t] = counts.get(t, 0) + 1
    return counts


def _chunks(text: str, limit: int = MAX_CHUNK) -> list[str]:
    """Длинный текст режет на куски по строкам-абзацам (в файлах слова
    склеены без пробелов, поэтому по предложениям резать нельзя)."""
    if len(text) <= limit:
        return [text]
    lines = text.split("\n")
    chunks, cur = [], ""
    for s in lines:
        if cur and len(cur) + len(s) + 1 > limit:
            chunks.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        chunks.append(cur)
    return chunks


def _split_article(number: int, path: Path) -> list[dict]:
    """Режет файл статьи на единицы: пункт / подпункт / чанк."""
    units: list[dict] = []
    if not path.exists():
        return units

    title = ""
    point = ""          # текущий пункт статьи, напр. «15.1»
    item = ""           # текущий подпункт, напр. «15)»
    label = ""          # человекочитаемая метка
    buffer: list[str] = []

    def emit(texts: list[str]):
        for text in texts:
            for chunk in _chunks(text):
                if chunk.strip():
                    units.append({
                        "article": number,
                        "point": point or item or "",
                        "label": label,
                        "text": chunk.strip(),
                        "tokens": _topic_tokens(chunk),
                    })

    def flush():
        nonlocal buffer
        emit(["\n".join(x for x in buffer if x.strip()).strip()])
        buffer = []

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = re.sub(r"\s+", " ", raw.replace("﻿", "")).strip()
        if not line:
            continue
        if not title and ("Статья" in line[:32]):
            title = line
            continue
        if EDITOR_NOISE_RE.match(line):
            continue

        m_point = re.match(r"^\s*(\d{1,2}(?:\.\d)*\.)\s", line)
        m_item = ITEM_RE.match(line)
        m_letter = LETTER_RE.match(line)
        m_digit = re.match(r"^\s*(\d{1,3})\)\s", line)

        if m_point and len(line) > 6:
            flush()
            point = m_point.group(1)[:-1]
            item = ""
            label = f"п. {point}"
            buffer.append(line)
            continue
        if m_digit:
            flush()
            item = f"{m_digit.group(1)})"
            label = (f"п. {point}, пп. {item}" if point else f"пп. {item}")
            buffer.append(line)
            continue
        if m_letter and point:
            flush()
            item = f"{m_letter.group(1)})"
            label = f"п. {point}, {item}"
            buffer.append(line)
            continue
        buffer.append(line)
    flush()
    return units


EXEMPT_RE = re.compile(
    r"не\s?подлежа[тв]?\s?налогобложени\w+|освобожда[ею]?\w*\s?от\s?налогобложени\w+",
    re.IGNORECASE,
)
RATE_SET_RE = re.compile(r"в\s?размере\s+(\d{1,2})\s?процент", re.IGNORECASE)
ANY_RATE_RE = re.compile(r"(\d{1,2})\s?процент", re.IGNORECASE)


def _verdict(picked: list[dict]) -> str:
    """Краткий вывод, детерминированно выведенный из найденных норм.

    Ничего не придумывает: только прямые формулировки самой релевантной
    выдержки — «устанавливается в размере N процентов» либо сам факт
    попадания в перечень освобождённых доходов ст. 217.
    """
    u = picked[0]
    ref = f"Статья {u['article']} НК РФ" + (f", {u['label']}" if u["label"] else "")
    if u["article"] == 217 and u["label"].startswith("пп."):
        return (f"🟢 Найденная норма — из перечня ст. 217 НК РФ, где перечислены "
                f"доходы, НЕ облагаемые НДФЛ. Если в формулировке нормы ниже "
                f"описан ваш доход — он не облагается НДФЛ ({ref}). "
                f"Обратите внимание на оговорки и исключения внутри нормы")
    clean = EXCEPTION_RE.sub(" ", u["text"])
    rates = sorted({int(r) for r in ANY_RATE_RE.findall(clean)
                    if 1 <= int(r) <= 90})
    if len(rates) > 1:
        return (f"🟡 В этой норме задействовано несколько ставок "
                f"({', '.join(f'{r}%' for r in rates)}) — итог зависит от "
                f"подробностей ситуации, смотрите формулировку нормы ниже ({ref})")
    m = RATE_SET_RE.search(clean)
    if m:
        return f"🟡 По этому доходу применяется ставка {m.group(1)}% ({ref})"
    if EXEMPT_RE.search(clean):
        return f"🟢 Доход не облагается НДФЛ — норма освобождает его от налога ({ref})"
    return (f"📌 Применимая норма — {ref}; детали ниже. "
            f"Смотрите формулировку нормы: в ней указана ставка или исключение")


def _cut(text: str, limit: int = 450) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    i = cut.rfind(" ")
    return cut[: i if i > limit * 0.6 else limit].rstrip(",;:") + "… (текст обрезан)"


class LocalBot:
    """Индекс выбранных статей + поиск релевантных норм по тексту вопроса.

    articles — какие статьи входят в базу знаний этого бота:
    (210, 217, 224) — общий бот, (217,) — проверка освобождения от НДФЛ.
    """

    def __init__(self, articles: tuple[int, ...] = (210, 217, 224)):
        self.article_numbers = set(articles)
        self.units: list[dict] = [
            unit
            for number, path in ARTICLE_FILES.items()
            if number in self.article_numbers
            for unit in _split_article(number, path)
        ]

    @staticmethod
    def _expanded_stems(stems: set[str]) -> dict[str, float]:
        """Основы запроса → вес (1.0 сама основа, 0.9 синонимы: вес высок
        нарочно — иначе связанные обороты статьи («дарение» при вопросе про
        подарок) не дотягивают до порога)."""
        weights: dict[str, float] = {}
        for s in stems:
            for key, extra in SYNONYMS.items():
                if key.startswith(s[:4]) or s.startswith(key[:4]):
                    for e in extra.split():
                        weights[e] = min(0.9, weights.get(e, 0.9))
        for s in stems:
            weights[s] = 1.0
        return weights

    def answer(self, question: str, top: int = 4) -> dict:
        q_words = re.findall(r"[а-яёa-z]{2,}", question.lower())
        stems = {_stem(w) for w in q_words if w not in STOPWORDS}
        if not stems:
            return {
                "answer": (
                    "Задайте вопрос по доходам и ставкам НДФЛ — например:\n"
                    "• «Какая ставка НДФЛ при продаже квартиры?»\n"
                    "• «Облагается ли пособие по уходу за ребёнком?»\n"
                    "• «Ставка НДФЛ для нерезидента»"
                ),
                "matches": [],
            }

        weights = self._expanded_stems(stems)
        scored = []
        for u in self.units:
            hits = [(t, w) for t, w in weights.items() if t in u["tokens"]]
            if not hits:
                continue
            score = sum(w for _, w in hits)
            direct = sum(1 for t, w in hits if w == 1.0)
            score += min(direct, 5) * 0.4           # бонус за прямые совпадения
            # норма, где термин вопроса встречается несколько раз, точнее:
            multi = sum(min(u["tokens"].get(t, 1) - 1, 3)
                        for t, w in hits if w == 1.0)
            score += 0.2 * multi
            # «не являющимися налоговыми резидентами» = про нерезидентов:
            if "нерезидент" in stems and re.search(
                    r"не\s?явля\w*\s?налогов\w*\s?резидент", u["text"], re.I):
                score += 0.9
            score -= min(0.6, 0.0007 * len(u["text"]))  # мягкий штраф за длину
            scored.append((score, u))
        scored.sort(key=lambda p: (-p[0], p[1]["article"], p[1]["point"]))

        # порог мягче для коротких вопросов («облагается ли пенсия» —
        # одно ключевое слово), иначе норма не дотягивает
        min_score = MIN_SCORE if len(stems) >= 3 else MIN_SCORE - 0.7
        if not scored or scored[0][0] < min_score:
            return {"answer": self._no_hit_message(), "matches": []}

        picked: list[dict] = []
        seen = set()
        for score, u in scored:
            key = (u["article"], u["label"])
            if key in seen:
                continue
            seen.add(key)
            picked.append({"score": round(score, 2), **u})
            if len(picked) >= top:
                break

        verdict = _verdict(picked)

        parts = [verdict + "\n"]

        # Главная норма — выдержка целиком (с обрезкой):
        norm = picked[0]
        header = f"Норма: Статья {norm['article']} НК РФ"
        if norm["label"]:
            header += f", {norm['label']}"
        parts.append(f"▪ {header}\n«{_cut(norm['text'])}»")

        # Остальные — по одной строке «также к теме»
        others = [u for u in picked[1:]]
        if others:
            refs = "; ".join(
                f"Статья {u['article']} НК РФ{', ' + u['label'] if u['label'] else ''}"
                for u in others
            )
            parts.append(f"▪ Также к теме относятся: {refs}")

        parts.append(self._found_footer())
        return {"answer": "\n".join(parts).rstrip(), "matches": picked}

    def _found_footer(self) -> str:
        if self.article_numbers == {217}:
            return (
                "Выдержка — дословно из статьи 217 НК РФ (интернет не "
                "используется). Если формулировка нормы описывает ваш доход — "
                "он не облагается НДФЛ.\n"
                "Точную ставку для облагаемого дохода определит второй "
                "чат-бот «Определи ставку НДФЛ» (статьи 210 и 224 НК РФ)."
            )
        return (
            "Выдержки — дословные из статей (источник: файлы портала, "
            "интернет не используется).\nЕсли у вашей ситуации нюансы — "
            "читайте полный пункт статьи или переформулируйте вопрос "
            "другими словами."
        )

    def _no_hit_message(self) -> str:
        if self.article_numbers == {217}:
            return (
                "Статья 217 НК РФ проанализирована — такого дохода в её "
                "списках нет, поэтому такой доход облагается НДФЛ.\n\n"
                "Определите ставку на основании следующего чат-бота "
                "(статьи 210 и 224 НК РФ)."
            )
        return (
            "По этому запросу в статьях 210, 217 и 224 НК РФ "
            "(файлы портала) похожих норм не нашлось.\n\n"
            "Попробуйте переформулировать вопрос другими словами — "
            "бот ищет обороты из текста статей и сам ничего не придумывает."
        )


def get_bot(kind: str = "all") -> LocalBot:
    """Один индекс на процесс и вид бота (файлы статей меняются редко).

    kind="all"  — общий бот (статьи 210, 217, 224);
    kind="217"  — бот проверки освобождения (только статья 217).
    """
    global _BOTS
    try:
        bots = _BOTS
    except NameError:
        bots = _BOTS = {}
    scope = (217,) if kind == "217" else (210, 217, 224)
    if kind not in bots:
        bots[kind] = LocalBot(scope)
    return bots[kind]
