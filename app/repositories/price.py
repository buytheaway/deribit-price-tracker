from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.types import Ticker
from app.models.price import Price


class PriceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, ticker: Ticker, price: Decimal, timestamp: int) -> Price:
        record = Price(ticker=ticker.value, price=price, timestamp=timestamp)
        self._session.add(record)
        await self._session.flush()
        return record

    async def list_by_ticker(
        self, ticker: Ticker, *, start: int | None = None, end: int | None = None
    ) -> list[Price]:
        query = select(Price).where(Price.ticker == ticker.value)
        if start is not None:
            query = query.where(Price.timestamp >= start)
        if end is not None:
            query = query.where(Price.timestamp < end)
        query = query.order_by(Price.timestamp.asc(), Price.id.asc())
        return list((await self._session.scalars(query)).all())

    async def latest(self, ticker: Ticker) -> Price | None:
        query = (
            select(Price)
            .where(Price.ticker == ticker.value)
            .order_by(Price.timestamp.desc(), Price.id.desc())
            .limit(1)
        )
        return await self._session.scalar(query)
