"""Чат-боты по НДФЛ (этап 3).

Три вида бтов, выбираются полем bot в запросе:
- "217"   — бот 1 «Определи, облагается или нет доход»: ПОЛНОСТЬЮ
            локальный, только статья 217 (chatbot/local_bot.py).
- "rates" — бот 2 «Определи ставку НДФЛ»: база знаний
            docs/2-й чат бот/ndfl_rates_kb.md (ст. 210 и 224 НК РФ),
            ответ формирует модель glm-5.3-flash через ИИ-шлюз
            (chatbot/rates_bot.py, ретривер Маршрутизатор+топ-2).
- "all"   — общий локальный бот по трём файлам статей (остался
            от ранней версии, страницей не используется).

Историю пишем в chat_messages.
"""
from fastapi import APIRouter
from pydantic import BaseModel

from backend.database import get_connection
from chatbot.local_bot import get_bot
from chatbot.rates_local_bot import ask_local_rates

router = APIRouter()


class Question(BaseModel):
    message: str
    bot: str = "all"   # "all" | "217" | "rates"


@router.post("")
async def ask(payload: Question):
    question = payload.message.strip()
    if not question:
        return {"answer": "Введите текст вопроса."}

    if payload.bot == "rates":
        # локальный детерминированный бот-2 (Маршрутизатор ст. 210/224 кодом).
        # GLM-версия сохранена в chatbot/rates_bot.py и не используется.
        result = ask_local_rates(question)
        answer, extra = result["answer"], {}
    else:
        result = get_bot(payload.bot).answer(question)
        answer, extra = result["answer"], {"matches": result.get("matches", [])}

    with get_connection() as conn:
        conn.executemany(
            "INSERT INTO chat_messages (role, content) VALUES (?, ?)",
            [(f"user[{payload.bot}]", question), (f"bot[{payload.bot}]", answer)],
        )
    return {"answer": answer, **extra}


class CalcRequest(BaseModel):
    income: float
    year: int = 2026


@router.post("/calculate")
def calculate(req: CalcRequest):
    """Детерминированный расчёт НДФЛ по шкале ст. 224 (черновик, этап 3)."""
    from chatbot.calculator import calc_ndfl, CalcError
    from fastapi import HTTPException
    try:
        return calc_ndfl(req.income, req.year)
    except CalcError as e:
        raise HTTPException(422, str(e))
