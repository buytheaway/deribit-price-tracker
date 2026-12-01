from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from aioresponses import aioresponses
from sqlalchemy import func, select

from app.clients.deribit import DeribitClient
from app.core.config import Settings
from app.core.types import PriceObservation, Ticker
from app.models.price import Price
from app.repositories.price import PriceRepository
from app.services.price import PriceCollectionService, PriceService
from app.worker.tasks import collect_price

pytestmark = pytest.mark.integration


async def seed_boundary_prices(database) -> tuple[int, list[Price]]:
    start = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp())
    # Insert out of timestamp order, including a tie to exercise the id tie-breaker.
    rows = [
        Price(ticker="btc_usd", price=Decimal("10"), timestamp=start + 86400),
        Price(ticker="btc_usd", price=Decimal("20"), timestamp=start + 86399),
        Price(ticker="btc_usd", price=Decimal("30"), timestamp=start),
        Price(ticker="btc_usd", price=Decimal("40"), timestamp=start - 1),
        Price(ticker="btc_usd", price=Decimal("50"), timestamp=start),
        Price(ticker="eth_usd", price=Decimal("60"), timestamp=start),
    ]
    async with database.session() as session, session.begin():
        session.add_all(rows)
    return start, rows


async def test_repository_sorting_and_ticker_isolation(database, session):
    _, rows = await seed_boundary_prices(database)
    records = await PriceRepository(session).list_by_ticker(Ticker.BTC_USD)
    assert [record.id for record in records] == [
        rows[3].id,
        rows[2].id,
        rows[4].id,
        rows[1].id,
        rows[0].id,
    ]


async def test_latest_uses_id_to_break_timestamp_ties(database, session):
    async with database.session() as writer, writer.begin():
        rows = [
            Price(ticker="btc_usd", price=Decimal("2"), timestamp=20),
            Price(ticker="btc_usd", price=Decimal("3"), timestamp=20),
            Price(ticker="btc_usd", price=Decimal("1"), timestamp=10),
            Price(ticker="eth_usd", price=Decimal("4"), timestamp=30),
        ]
        writer.add_all(rows)
    latest = await PriceRepository(session).latest(Ticker.BTC_USD)
    assert latest.id == rows[1].id


async def test_service_filters_half_open_utc_day_in_sql(database, session):
    _, rows = await seed_boundary_prices(database)
    records = await PriceService(PriceRepository(session)).prices_by_date(
        Ticker.BTC_USD, date(2026, 12, 1)
    )
    assert [record.id for record in records] == [rows[2].id, rows[4].id, rows[1].id]


async def test_decimal_roundtrip_and_committed_visibility(database, session):
    source = AsyncMock(spec=DeribitClient)
    source.get_index_price.return_value = PriceObservation(
        Ticker.BTC_USD, Decimal("123456789012.12345678"), 1796083200
    )
    async with database.session() as writer, writer.begin():
        await PriceCollectionService(PriceRepository(writer), source).collect(Ticker.BTC_USD)
    record = await PriceRepository(session).latest(Ticker.BTC_USD)
    assert isinstance(record.price, Decimal)
    assert record.price == Decimal("123456789012.12345678")


async def test_rollback_leaves_no_partial_insert(database, session):
    with pytest.raises(RuntimeError):
        async with database.session() as writer, writer.begin():
            await PriceRepository(writer).add(Ticker.BTC_USD, Decimal("123.12345678"), 1)
            raise RuntimeError("failure after flush")
    assert await session.scalar(select(func.count()).select_from(Price)) == 0


async def test_all_endpoints_against_real_postgresql(database, api_client):
    start, _ = await seed_boundary_prices(database)
    response = await api_client.get("/api/v1/prices", params={"ticker": "btc_usd"})
    assert response.status_code == 200
    assert [row["price"] for row in response.json()] == [
        "40.00000000",
        "30.00000000",
        "50.00000000",
        "20.00000000",
        "10.00000000",
    ]
    response = await api_client.get("/api/v1/prices/latest", params={"ticker": "btc_usd"})
    assert response.status_code == 200
    assert response.json()["timestamp"] == start + 86400
    response = await api_client.get(
        "/api/v1/prices/by-date", params={"ticker": "btc_usd", "date": "2026-12-01"}
    )
    assert response.status_code == 200
    assert [row["price"] for row in response.json()] == [
        "30.00000000",
        "50.00000000",
        "20.00000000",
    ]
    assert (await api_client.get("/health")).json() == {"status": "ok"}


async def test_empty_postgresql_endpoint_contract(api_client):
    assert (await api_client.get("/api/v1/prices", params={"ticker": "btc_usd"})).json() == []
    latest = await api_client.get("/api/v1/prices/latest", params={"ticker": "btc_usd"})
    assert latest.status_code == 404
    by_date = await api_client.get(
        "/api/v1/prices/by-date", params={"ticker": "btc_usd", "date": "2026-12-01"}
    )
    assert by_date.json() == []


async def test_worker_collection_commits_real_decimal(database, migrated_database_url, session):
    settings = Settings(_env_file=None, database_url=migrated_database_url)
    with aioresponses() as mocked:
        mocked.get(
            "https://www.deribit.com/api/v2/public/get_index_price?index_name=eth_usd",
            body='{"jsonrpc":"2.0","result":{"index_price":2345.12345678}}',
        )
        record = await collect_price(Ticker.ETH_USD, settings)
    persisted = await PriceRepository(session).latest(Ticker.ETH_USD)
    assert persisted.id == record.id
    assert persisted.price == Decimal("2345.12345678")
