"""Бот 2 «Определи ставку НДФЛ» — ПОЛНОСТЬЮ ЛОКАЛЬНЫЙ, без модели.

Алгоритм — кодированный Маршрутизатор из базы знаний
docs/2-й чат бот/ndfl_rates_kb.md (ст. 210 и 224 НК РФ):

  Шаг 1: иноагент → 30% на всё (п. 6 ст. 224 НК РФ)
  Шаг 2: нерезидент → раздел 4 базы знаний (льготники ЕАЭС/ВКС/патент →
         шкала 13–22%, дивиденды/вклады → 15%, МХК → 5%, прочее → 30%)
  Шаг 3: спецставки резидентов 35% / 9% (п. 2 и п. 5 ст. 224 НК РФ)
  Шаг 4: корзина А / Б / В (п. 2.1, 6, 6.1-6.2 ст. 210 → п. 1, 1.1, 1.2 ст. 224)

Доход классифицируется словоморфным поиском (тот же стеммер, что у
бота 1) по перечням корзин и Словарю базы знаний. Цифры шкал —
фиксированные константы из базы знаний, считает код. Никаких запросов
в интернет. GLM-версия сохранена в chatbot/rates_bot.py и не
используется (модуль не тронут — можно вернуться к ней позже).
"""
from __future__ import annotations

import re

from chatbot.local_bot import _stem, STOPWORDS


# ── Шкалы ставок (раздел 3 базы знаний; константы сверены с файлом) ─────
# limits: (порог_включительно, ставка_на_часть_свыше_предыдущего_порога);
# consts: накопленный налог за все пороги левее ступени
SCALES = {
    "A": {"limits": [(2_400_000, 0.13), (5_000_000, 0.15), (20_000_000, 0.18),
                     (50_000_000, 0.20), (float("inf"), 0.22)],
          "consts": [0, 312_000, 702_000, 3_402_000, 9_402_000],
          "label": "Корзина А (п. 1 ст. 224 НК РФ)"},
    "B": {"limits": [(2_400_000, 0.13), (float("inf"), 0.15)],
          "consts": [0, 312_000],
          "label": "Корзина Б (п. 1.1 ст. 224 НК РФ)"},
    "V": {"limits": [(5_000_000, 0.13), (float("inf"), 0.15)],
          "consts": [0, 650_000],
          "label": "Корзина В (п. 1.2 ст. 224 НК РФ)"},
}

# ── Шаг 2: льготные категории нерезидентов (п. 3.1 ст. 224 НК РФ) ──────
NONRES_LUCKY_GROUPS = [
    "еаэс беларус белорус казахстан армени киргиз",
    "внс высококвалифицир",
    "патент",
    "пересел соотчественник программ",
    "экипаж суд флаг",
    "бежен убежищ временн",
    "дистанционн удаленн",
]

# ── Шаг 3: спецставки резидентов (раздел 5 базы знаний) ────────────────
SPECIAL_35 = {
    "рекламный приз": ("рекламн розыгрыш маркетингов", "приз выигрыш сюрприз"),
    "материальная выгода": ("матвыгода материальн выгода экономи беспроцентн льготн",
                            "займ кредит заём процент"),
}
SPECIAL_9 = {
    "ипотека 2007": ("ипотечн", "облигац доверител сертификат"),
}

# ── Шаг 4: корзины — группы признаков дохода (по Словарю базы знаний) ───
BASKETS = {
    "A": {
        "title": "Корзина А — основная совокупность баз",
        "refs": "п. 2.1 ст. 210 → п. 1 ст. 224 НК РФ",
        "groups": [
            "зарплат оклад преми отпускн вознагражден трудовая работа работник",
            "гпх подряд исполнител договорн возмездн",
            "аренд сда сдавал внаем",
            "выигрыш лотере казино азарт букмекер тотализатор",
            "инвесттовариществ",
            "кик контролируем иностранн структур",
            "майнинг добыч",
        ],
    },
    "B": {
        "title": "Корзина Б — инвестиции, имущество и вклады",
        "refs": "п. 6 ст. 210 → п. 1.1 ст. 224 НК РФ",
        "groups": [
            "продажа продал реализа недвижим квартир дом участк автомобил гараж имуществ дол",
            "подарок подарк дар получена в дар дарение квартиро автомобил акци дол",
            "дивиденд долев участ распределение прибыль ооо",
            "вклад депозит процент накопительный",
            "ценный бумаг акци облигац пфи брокер иис репо займ ценными",
            "цфа цифровой финансов актив",
            "продал продажа покупк выбытие обмен крипто биткоин usdt цифров валюто",
            "страховая страховку пенсионн долгосрочн сбережен",
            "доля дол уставн капитал ооо реализация продажи",
        ],
    },
    "V": {
        "title": "Корзина В — СВО и Крайний Север",
        "refs": "п. 6.1 и 6.2 ст. 210 → п. 1.2 ст. 224 НК РФ",
        "groups": [
            "сво военн мобилизов доброволец контракт участ",
            "северн надбавк полярк районн коэффициент крайн север средн заработк",
        ],
    },
}


def parse_money(question: str) -> float | None:
    """Извлекает сумму из текста: «300 000», «3 млн», «1,5 млн», «12 тыс».
    Если указана месячная сумма — умножает на 12 (проговаривается в ответе)."""
    values = []
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(млн|тыс|тысяч)", question.lower()):
        num = float(m.group(1).replace(",", ".").replace(" ", ""))
        values.append(num * 1_000_000 if m.group(2) == "млн" else num * 1_000)
    for m in re.finditer(r"\d[\d\s]{2,10}\d|\d{5,9}", question):
        raw = m.group(0).replace(" ", "")
        if raw.isdigit():
            values.append(float(raw))
    values = [v for v in values if 0 < v < 1_000_000_000]
    if not values:
        return None
    yearly = max(values)
    if re.search(r"месяц", question.lower()):
        yearly *= 12
    return yearly


def apply_scale(scale_key: str, income: float | None) -> str:
    """Либо перечисление полной шкалы (income is None), либо расчёт по сумме."""
    s = SCALES[scale_key]
    if income is None:
        lines, prev = [], 0.0
        for i, (limit, rate) in enumerate(s["limits"]):
            if limit == float("inf"):
                lines.append(f"  • свыше {fmt(prev)} руб.: {fmt(s['consts'][i])} руб. + {pct(rate)}")
            elif i == 0:
                lines.append(f"  • до {fmt(limit)} руб. включительно: {pct(rate)}")
            else:
                lines.append(f"  • свыше {fmt(prev)} до {fmt(limit)} руб. включительно: "
                             f"{fmt(s['consts'][i])} руб. + {pct(rate)}")
            prev = limit
        return "\n".join(lines)

    tax, prev, marginal = 0.0, 0.0, 0.0
    for i, (limit, rate) in enumerate(s["limits"]):
        if income <= limit:
            tax += (income - prev) * rate
            marginal = rate
            break
        tax += (limit - prev) * rate
        prev = limit
        marginal = rate
    eff = tax / income if income else 0
    return (f"годовой доход {fmt(income)} руб. → налог {fmt(round(tax, 2))} руб. "
            f"(эффективная ставка {eff:.1%}, маржинальная {pct(marginal)})")


def fmt(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".00", "")


def pct(r: float) -> str:
    return f"{r * 100:.0f}%"


def _norm_group(group: str) -> frozenset[str]:
    """Слова признак-группы прогоняем через тот же стеммер, что и вопрос:
    иначе handwritten основы ('подарк') не совпадут с реальными ('подар')."""
    return frozenset(_stem(w) for w in group.split() if _stem(w))


def _q_tokens(question: str) -> set[str]:
    return {t for t in (_stem(w) for w in re.findall(r"[а-яёa-z]{2,}", question.lower()))
            if t not in STOPWORDS}


def _group_hits(q_tokens: set[str], groups: list[str]) -> int:
    """Сколько групп признаков присутствует в вопросе (группы стеммируются)."""
    hits = 0
    for g in groups:
        tokens = _norm_group(g)
        if tokens & q_tokens:
            hits += 1
    return hits


def _hits_detail(q_tokens: set[str], groups: list[str]) -> list[str]:
    """Основы слов из сработавших групп — для обоснования ответа."""
    out = []
    for g in groups:
        tokens = _norm_group(g)
        hit = sorted(tokens & q_tokens)
        if hit:
            out.append(hit[0])
    return out


# ── распознавание статуса ───────────────────────────────────────────────
def _detect_agent(q: str) -> bool:
    return bool(re.search(r"иноагент|иностранн\w*\s+агент", q.lower()))


def _detect_nonresident(q: str) -> bool:
    ql = q.lower()
    if re.search(r"нерезидент", ql):
        return True
    if re.search(r"не\s?(?:явля\w*|стал\w*|являюсь|признан\w*)[^.]{0,20}резидент", ql):
        return True
    if re.search(r"резидент[а-яё]*\s+ещ[её]\s+не\s+стал", ql):
        return True
    if re.search(r"не\s+стал\w*\s+резидент", ql):
        return True
    return False


# ── шаги маршрутизатора ─────────────────────────────────────────────────
def _special_rate(q_tokens: set[str]) -> tuple[str | None, str, str]:
    """Шаг 3 → (ставка, название дохода, ссылка) либо (None, '', '')."""
    for name, (grp_a, grp_b) in SPECIAL_35.items():
        if _group_hits(q_tokens, [grp_a]) and _group_hits(q_tokens, [grp_b]):
            return "35%", name, "п. 2 ст. 224 НК РФ (раздел 5 базы знаний)"
    for name, (grp_a, grp_b) in SPECIAL_9.items():
        if _group_hits(q_tokens, [grp_a]) and _group_hits(q_tokens, [grp_b]):
            return "9%", name, "п. 5 ст. 224 НК РФ (раздел 5 базы знаний)"
    return None, "", ""


def _nonresident_answer(q_tokens: set[str], income: float | None) -> str:
    """Раздел 4 базы знаний: ставки для нерезидентов."""
    if _group_hits(q_tokens, NONRES_LUCKY_GROUPS):
        detail = " — вы относитесь к льготным категориям п. 3.1 ст. 224 НК РФ"
        return _scale_answer("A", income, detail,
                             "п. 3.1 ст. 224 НК РФ (раздел 4 базы знаний)", "нерезидент РФ")
    if _group_hits(q_tokens, ["мхк международн холдинг публика"]):
        return (f"▪ Ставка: **5%** — дивиденды публичных международных "
                f"холдинговых компаний (действует до 01.01.2029, п. 3 ст. 224 НК РФ).")
    if _group_hits(q_tokens, ["дивиденд дивиденды", "вклад депозит процент"]):
        return ("▪ Ставка: **15%** независимо от суммы — дивиденды от российских "
                "организаций или проценты по вкладам в банках РФ "
                "(п. 3 ст. 224 НК РФ, раздел 4 базы знаний).")
    return ("▪ Ставка: **30%** — базовая ставка для нерезидента РФ для этого "
            "дохода (п. 3 ст. 224 НК РФ, раздел 4 базы знаний). Для льготных "
            "категорий (ЕАЭС, ВКС, патент, беженцы и др.) ставка 13–22%: "
            "укажите основание работы/дохода, если оно есть.")


def _scale_answer(scale_key: str, income: float | None, note: str,
                  refs: str, status: str) -> str:
    s = SCALES[scale_key]
    parts = [
        f"▪ Шкала для {s['label']}:", apply_scale(scale_key, None)
    ]
    extra = ""
    if income is not None:
        extra = "\n▪ Расчёт по вашему доходу:\n" + apply_scale(scale_key, income)
    return (
        f"▪ Статус: {status}{note}\n"
        f"▪ Правила: {refs}\n" + "\n".join(parts) + "\n" + extra
    )


def ask_local_rates(question: str) -> dict:
    """Ответ бота 2: вердикт по Маршрутизатору + обоснование."""
    q_tokens = _q_tokens(question)
    ql = question.lower()
    income = parse_money(question)

    steps = []  # протокол пройденных шагов

    # Шаг 1: иноагент
    if _detect_agent(ql):
        return {"answer": (
            "▪ Шаг 1 (п. 6 ст. 224 НК РФ): статус иностранного агента.\n"
            "▪ Ставка: **30% ко всем доходам** за год, в котором статус действовал "
            "хотя бы один день; прогрессивные и льготные ставки не применяются.")}

    # Шаг 2: нерезидент?
    if _detect_nonresident(question):
        steps.append("Шаг 2: статус — нерезидент РФ")
        return {"answer": "▪ " + steps[0] + "\n" + _nonresident_answer(q_tokens, income)}

    special, name, ref = _special_rate(q_tokens)
    if special:
        note = ""
        if special == "35%":
            note = " (35% применяется к части, превышающей необлагаемый лимит п. 28 ст. 217 НК РФ — 4 000 руб., если речь об рекламном призе)"
        return {"answer": (
            f"▪ Шаг 1: иностранного агента нет. Шаг 2: резидент РФ.\n"
            f"▪ Шаг 3 (специальные фиксированные ставки): доход «{name}» → "
            f"ставка **{special}** ({ref}).{note}")}

    # Шаг 4: корзины — только если есть и статус, и классификация
    basket_key, _ = _classify(q_tokens)
    if basket_key is None:
        return {"answer": (
            "Не удалось однозначно отнести доход к корзине А, Б или В.\n\n"
            "Уточните доход (например: зарплата / продажа квартиры / дивиденды / "
            "проценты по вкладу / майнинг / северные надбавки) и укажите "
            "налоговый статус.")}

    b = BASKETS[basket_key]
    hits = _hits_detail(q_tokens, b["groups"])
    income_line = ""
    if income is not None and re.search(r"месяц", ql):
        income_line = "(принял годовой доход = 12 × указанную месячную сумму)"
    scale_text = apply_scale(basket_key, income)
    return {"answer": (
        f"▪ Шаг 1: иностранного агента нет.\n"
        f"▪ Шаг 2: статус — резидент РФ "
        f"{'(явно указан)' if re.search(r'резидент', ql) else '(не указан — применил базовые правила резидента; если вы нерезидент, укажите это)'}.\n"
        f"▪ Шаг 3: специальные ставки 35% / 9% — не применяются.\n"
        f"▪ Шаг 4: доход отнесён к **{b['title']}** ({b['refs']}) по признакам: {', '.join(hits)}.\n"
        + (f"{income_line}\n" if income_line else "")
        + "▪ Применимая шкала:\n" + scale_text + "\n\n"
        "Корзины А, Б и В — изолированные совокупности баз: порог шкалы "
        "определяется по сумме доходов только внутри своей корзины. "
        "Если у вас был статус иностранного агента или вы нерезидент — "
        "сообщите, ставка изменится.")
}


def _classify(q_tokens: set[str]) -> tuple[str | None, dict]:
    """Шаг 4: ключ корзины по числу сработавших групп признаков.
    Словарь базы знаний (раздел 6): северные надбавки и районные
    коэффициенты относятся к Корзине В даже среди зарплатных доходов —
    даём этим признакам прямой приоритет."""
    north_svo = {"северн", "надбавк", "районн", "коэффициент", "полярк",
                 "крайн", "сво", "военн", "мобилизов", "доброволец"}
    if q_tokens & north_svo:
        return "V", BASKETS
    best_key, best_hits = None, 0
    for key, b in BASKETS.items():
        hits = _group_hits(q_tokens, b["groups"])
        if hits > best_hits:
            best_key, best_hits = key, hits
    return (best_key if best_hits > 0 else None), BASKETS
