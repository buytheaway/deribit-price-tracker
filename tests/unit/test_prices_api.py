from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest

from app.api.dependencies import get_price_service
from app.core.types import Ticker
from app.main import create_app
from app.models.price import Price
from app.services.price import PriceService

PATHS = ["/api/v1/prices", "/api/v1/prices/latest", "/api/v1/prices/by-date"]


@pytest.fixture
def service():
    service = AsyncMock(spec=PriceService)
    service.list_prices.return_value = []
    service.latest_price.return_value = None
    service.prices_by_date.return_value = []
    return service


@pytest.fixture
def api(service):
    app = create_app()
    app.dependency_overrides[get_price_service] = lambda: service
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(api):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def price():
    return Price(id=1, ticker="btc_usd", price=Decimal("12345.12345678"), timestamp=1796083200)


async def test_list_prices_and_decimal_serialization(client, service, price):
    service.list_prices.return_value = [price]
    response = await client.get(PATHS[0], params={"ticker": "btc_usd"})
    assert response.status_code == 200
    assert response.json() == [
        {"ticker": "btc_usd", "price": "12345.12345678", "timestamp": 1796083200}
    ]
    service.list_prices.assert_awaited_once_with(Ticker.BTC_USD)


async def test_latest_price(client, service, price):
    service.latest_price.return_value = price
    response = await client.get(PATHS[1], params={"ticker": "btc_usd"})
    assert response.status_code == 200
    assert response.json()["price"] == "12345.12345678"
    service.latest_price.assert_awaited_once_with(Ticker.BTC_USD)


async def test_by_date_prices(client, service, price):
    service.prices_by_date.return_value = [price]
    response = await client.get(PATHS[2], params={"ticker": "btc_usd", "date": "2026-12-01"})
    assert response.status_code == 200
    assert len(response.json()) == 1
    service.prices_by_date.assert_awaited_once_with(Ticker.BTC_USD, date(2026, 12, 1))


@pytest.mark.parametrize("path", PATHS)
async def test_ticker_is_required(client, path):
    response = await client.get(path, params={"date": "2026-12-01"})
    assert response.status_code == 422
    assert any(error["loc"] == ["query", "ticker"] for error in response.json()["detail"])


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("ticker", ["doge_usd", "BTC_USD", "", "btc"])
async def test_invalid_ticker(client, path, ticker):
    response = await client.get(path, params={"ticker": ticker, "date": "2026-12-01"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "day", [None, "not-a-date", "2026-02-30", "2026-1-01", "1796083200", "2026-12-01T00:00Z"]
)
async def test_invalid_or_missing_date(client, day):
    params = {"ticker": "btc_usd"}
    if day is not None:
        params["date"] = day
    response = await client.get(PATHS[2], params=params)
    assert response.status_code == 422


@pytest.mark.parametrize("ticker", list(Ticker))
async def test_empty_database_response_contract(client, ticker):
    assert (await client.get(PATHS[0], params={"ticker": ticker.value})).json() == []
    response = await client.get(PATHS[1], params={"ticker": ticker.value})
    assert response.status_code == 404
    response = await client.get(PATHS[2], params={"ticker": ticker.value, "date": "2026-12-01"})
    assert response.status_code == 200
    assert response.json() == []


async def test_openapi_describes_required_queries_and_string_price(client):
    schema = (await client.get("/openapi.json")).json()
    for path in PATHS:
        ticker = next(
            p for p in schema["paths"][path]["get"]["parameters"] if p["name"] == "ticker"
        )
        assert ticker["required"] is True
    assert (
        schema["components"]["schemas"]["PriceResponse"]["properties"]["price"]["type"] == "string"
    )
