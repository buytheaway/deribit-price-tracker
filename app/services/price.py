from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.clients.deribit import DeribitClient, DeribitInvalidResponse
from app.core.types import Ticker
from app.models.price import Price
from app.repositories.price import PriceRepository


class PriceService:
    def __init__(self, repository: PriceRepository) -> None:
        self._repository = repository

    async def list_prices(self, ticker: Ticker) -> list[Price]:
        return await self._repository.list_by_ticker(ticker)

    async def latest_price(self, ticker: Ticker) -> Price | None:
        return await self._repository.latest(ticker)

    async def prices_by_date(self, ticker: Ticker, day: date) -> list[Price]:
        start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
        return await self._repository.list_by_ticker(ticker, start=start, end=start + 86400)


class PriceCollectionService:
    def __init__(self, repository: PriceRepository, client: DeribitClient) -> None:
        self._repository = repository
        self._client = client

    async def collect(self, ticker: Ticker) -> Price:
        observation = await self._client.get_index_price(ticker)
        if observation.ticker != ticker:
            raise DeribitInvalidResponse("Response ticker does not match the request")
        # Normalize explicitly, rather than relying on implicit database rounding.
        with localcontext() as context:
            context.prec = 32
            price = observation.price.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
        if not price.is_finite() or not 0 < price < Decimal("1000000000000"):
            raise DeribitInvalidResponse("Price cannot be stored as NUMERIC(20,8)")
        return await self._repository.add(ticker, price, observation.timestamp)
