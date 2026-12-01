import re
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BeforeValidator

from app.api.dependencies import get_price_service
from app.core.types import Ticker
from app.models.price import Price
from app.schemas.price import PriceResponse
from app.services.price import PriceService

router = APIRouter(prefix="/api/v1/prices", tags=["prices"])
PriceServiceDependency = Annotated[PriceService, Depends(get_price_service)]
TickerQuery = Annotated[Ticker, Query(description="Required Deribit index name")]


def _validate_iso_date(value: object) -> object:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("Use a UTC date in YYYY-MM-DD format")
    return value


UtcDateQuery = Annotated[
    date,
    BeforeValidator(_validate_iso_date),
    Query(alias="date", description="UTC day in YYYY-MM-DD format"),
]


@router.get("", response_model=list[PriceResponse], summary="All prices for a ticker")
async def list_prices(ticker: TickerQuery, service: PriceServiceDependency) -> list[Price]:
    return await service.list_prices(ticker)


@router.get(
    "/latest",
    response_model=PriceResponse,
    responses={404: {"description": "No price has been collected for this ticker"}},
    summary="Latest price for a ticker",
)
async def latest_price(ticker: TickerQuery, service: PriceServiceDependency) -> Price:
    price = await service.latest_price(ticker)
    if price is None:
        raise HTTPException(status_code=404, detail="No price found for this ticker")
    return price


@router.get("/by-date", response_model=list[PriceResponse], summary="Prices for a UTC day")
async def prices_by_date(
    ticker: TickerQuery, day: UtcDateQuery, service: PriceServiceDependency
) -> list[Price]:
    return await service.prices_by_date(ticker, day)
