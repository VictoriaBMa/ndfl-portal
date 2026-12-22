"""Черновик детерминированного калькулятора НДФЛ (этап 3, черновик!).

Прогрессивная шкала п. 1 ст. 224 НК РФ. Пороги вписаны как код —
перед сдачей проекта сверить с актуальной редакцией статьи и
пометить дату редакции. Модель к цифрам не допускается.
"""
YEAR_LIMITS = {
    2025: [(2_400_000, 0.13), (5_000_000, 0.15), (20_000_000, 0.18),
           (50_000_000, 0.20), (float("inf"), 0.22)],
    2026: [(2_400_000, 0.13), (5_000_000, 0.15), (20_000_000, 0.18),
           (50_000_000, 0.20), (float("inf"), 0.22)],
}


class CalcError(ValueError):
    pass


def calc_ndfl(income: float, year: int = 2026) -> dict:
    """Прогрессивный расчёт: каждая часть дохода облагается своей ставкой."""
    limits = YEAR_LIMITS.get(year)
    if limits is None:
        raise CalcError(f"Год {year} не поддержан; доступно: {sorted(YEAR_LIMITS)}")
    if income <= 0:
        raise CalcError("доход должен быть положительным числом")

    tax = 0.0
    prev = 0.0
    for limit, rate in limits:
        if income <= limit:
            tax += (income - prev) * rate
            break
        tax += (limit - prev) * rate
        prev = limit

    return {
        "income": income,
        "year": year,
        "scale": "п. 1 ст. 224 НК РФ (черновик — сверить редакцию)",
        "tax": round(tax, 2),
        "net": round(income - tax, 2),
        "effective_rate": round(tax / income, 4),
    }
