"""FOUNDEX API: каталог стартапов для инвесторов.

Запуск: uvicorn app.main:app --reload  ->  документация: http://127.0.0.1:8000/docs
"""
import logging
from enum import Enum
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app.rates import RatesClient, RatesError, RatesTimeout, get_rates_client

logger = logging.getLogger("foundex")

app = FastAPI(
    title="FOUNDEX API",
    description="Каталог стартапов: инвестор видит короткий Hook, сумму, стадию и категорию проекта.",
    version="1.0.0",
)


class Category(str, Enum):
    ai = "AI"
    fintech = "FinTech"
    edtech = "EdTech"
    web3 = "Web3"
    mobile = "Mobile"


class Stage(str, Enum):
    idea = "Idea"
    prototype = "Prototype"
    mvp = "MVP"
    early = "Early Stage"
    revenue = "Revenue"
    growth = "Growth"


class StartupIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=60, examples=["EduAI"])
    hook: str = Field(..., min_length=10, max_length=200,
                      examples=["AI-платформа, которая помогает студентам готовиться к экзаменам"])
    category: Category
    stage: Stage
    team_size: int = Field(..., ge=1, le=100)
    amount_usd: int = Field(..., gt=0, le=10_000_000, description="Сколько инвестиций ищет команда, USD")

    @field_validator("name", "hook")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Поле не может состоять из пробелов")
        return value.strip()


class Startup(StartupIn):
    id: int


class StartupPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[Startup]


class Funding(BaseModel):
    startup_id: int
    amount_usd: int
    currency: str
    rate: float
    amount: float


class Store:
    """Простое хранилище в памяти."""

    def __init__(self):
        self.items: Dict[int, dict] = {}
        self.next_id = 1
        for s in SEED:
            self.add(s)

    def add(self, data: dict) -> dict:
        item = {"id": self.next_id, **data}
        self.items[self.next_id] = item
        self.next_id += 1
        return item


SEED = [
    {"name": "EduAI", "hook": "AI-платформа, которая помогает студентам персонализировать подготовку к экзаменам",
     "category": "EdTech", "stage": "MVP", "team_size": 3, "amount_usd": 25000},
    {"name": "PayNomad", "hook": "Кошелёк для фрилансеров Центральной Азии с выводом денег за минуту",
     "category": "FinTech", "stage": "Prototype", "team_size": 4, "amount_usd": 60000},
    {"name": "AgroVision", "hook": "Дрон и нейросеть находят больные растения на поле до того, как урожай погибнет",
     "category": "AI", "stage": "Early Stage", "team_size": 6, "amount_usd": 120000},
    {"name": "TokenRent", "hook": "Аренда жилья с залогом в смарт-контракте вместо наличных",
     "category": "Web3", "stage": "Idea", "team_size": 2, "amount_usd": 8000},
    {"name": "BusKG", "hook": "Мобильное приложение: где сейчас маршрутка и сколько ждать на остановке",
     "category": "Mobile", "stage": "Revenue", "team_size": 5, "amount_usd": 45000},
]

_store = Store()


def get_store() -> Store:
    return _store


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    """Любая непойманная ошибка превращается в аккуратный ответ 500 без трассировки."""
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка сервера"})


@app.get("/health", tags=["service"])
def health():
    return {"status": "ok"}


@app.get("/startups", response_model=StartupPage, tags=["startups"], summary="LIST: каталог стартапов")
def list_startups(
    category: Optional[Category] = None,
    stage: Optional[Stage] = None,
    min_amount: Optional[int] = Query(None, ge=0),
    max_amount: Optional[int] = Query(None, ge=0),
    search: Optional[str] = Query(None, min_length=2, max_length=50),
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    store: Store = Depends(get_store),
):
    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise HTTPException(status_code=400, detail="min_amount не может быть больше max_amount")
    items = list(store.items.values())
    if category:
        items = [s for s in items if s["category"] == category.value]
    if stage:
        items = [s for s in items if s["stage"] == stage.value]
    if min_amount is not None:
        items = [s for s in items if s["amount_usd"] >= min_amount]
    if max_amount is not None:
        items = [s for s in items if s["amount_usd"] <= max_amount]
    if search:
        q = search.lower()
        items = [s for s in items if q in s["name"].lower() or q in s["hook"].lower()]
    return {"total": len(items), "limit": limit, "offset": offset, "items": items[offset:offset + limit]}


@app.get("/startups/{startup_id}", response_model=Startup, tags=["startups"], summary="DETAIL: один стартап",
         responses={404: {"description": "Стартап не найден"}})
def get_startup(startup_id: int = Path(..., gt=0), store: Store = Depends(get_store)):
    if startup_id not in store.items:
        raise HTTPException(status_code=404, detail="Стартап не найден")
    return store.items[startup_id]


@app.post("/startups", response_model=Startup, status_code=201, tags=["startups"],
          responses={409: {"description": "Стартап с таким названием уже есть"}})
def create_startup(data: StartupIn, store: Store = Depends(get_store)):
    if any(s["name"].lower() == data.name.lower() for s in store.items.values()):
        raise HTTPException(status_code=409, detail="Стартап с таким названием уже есть")
    return store.add(data.model_dump(mode="json"))


@app.put("/startups/{startup_id}", response_model=Startup, tags=["startups"])
def update_startup(data: StartupIn, startup_id: int = Path(..., gt=0), store: Store = Depends(get_store)):
    if startup_id not in store.items:
        raise HTTPException(status_code=404, detail="Стартап не найден")
    store.items[startup_id] = {"id": startup_id, **data.model_dump(mode="json")}
    return store.items[startup_id]


@app.delete("/startups/{startup_id}", status_code=204, tags=["startups"])
def delete_startup(startup_id: int = Path(..., gt=0), store: Store = Depends(get_store)):
    if startup_id not in store.items:
        raise HTTPException(status_code=404, detail="Стартап не найден")
    del store.items[startup_id]


@app.get("/startups/{startup_id}/funding", response_model=Funding, tags=["startups"],
         summary="Сумма инвестиций в другой валюте (через внешний сервис курсов)",
         responses={502: {"description": "Сервис курсов вернул ошибку"},
                    504: {"description": "Сервис курсов не ответил вовремя"}})
def startup_funding(
    startup_id: int = Path(..., gt=0),
    currency: str = Query("KGS", min_length=3, max_length=3),
    store: Store = Depends(get_store),
    rates: RatesClient = Depends(get_rates_client),
):
    if startup_id not in store.items:
        raise HTTPException(status_code=404, detail="Стартап не найден")
    currency = currency.upper()
    if currency not in rates.SUPPORTED:
        raise HTTPException(status_code=400, detail=f"Валюта {currency} не поддерживается")
    try:
        rate = rates.usd_to(currency)
    except RatesTimeout:
        raise HTTPException(status_code=504, detail="Сервис курсов не ответил вовремя")
    except RatesError:
        raise HTTPException(status_code=502, detail="Сервис курсов валют недоступен")
    amount = store.items[startup_id]["amount_usd"]
    return {"startup_id": startup_id, "amount_usd": amount, "currency": currency,
            "rate": rate, "amount": round(amount * rate, 2)}
