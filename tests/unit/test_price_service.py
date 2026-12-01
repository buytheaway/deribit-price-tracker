from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.clients.deribit import DeribitClient, DeribitInvalidResponse, DeribitTemporaryError
from app.core.types import PriceObservation, Ticker
from app.models.price import Price
from app.repositories.price import PriceRepository
from app.services.price import PriceCollectionService, PriceService


@pytest.fixture
def repository():
    return AsyncMock(spec=PriceRepository)


@pytest.fixture
def deribit_client():
    return AsyncMock(spec=DeribitClient)


async def test_collection_persists_decimal_and_actual_receipt_timestamp(repository, deribit_client):
    deribit_client.get_index_price.return_value = PriceObservation(
        Ticker.BTC_USD, Decimal("98765.12345678"), 1796083201
    )
    expected = Price(ticker="btc_usd", price=Decimal("98765.12345678"), timestamp=1796083201)
    repository.add.return_value = expected

    result = await PriceCollectionService(repository, deribit_client).collect(Ticker.BTC_USD)

    repository.add.assert_awaited_once_with(Ticker.BTC_USD, Decimal("98765.12345678"), 1796083201)
    assert result is expected


async def test_collection_rounds_excess_scale_explicitly(repository, deribit_client):
    deribit_client.get_index_price.return_value = PriceObservation(
        Ticker.ETH_USD, Decimal("1234.123456785"), 1796083201
    )
    await PriceCollectionService(repository, deribit_client).collect(Ticker.ETH_USD)
    repository.add.assert_awaited_once_with(Ticker.ETH_USD, Decimal("1234.12345679"), 1796083201)


@pytest.mark.parametrize("price", ["0.000000001", "999999999999.999999999"])
async def test_rounding_outside_numeric_range_is_rejected(repository, deribit_client, price):
    deribit_client.get_index_price.return_value = PriceObservation(
        Ticker.BTC_USD, Decimal(price), 1796083201
    )
    with pytest.raises(DeribitInvalidResponse):
        await PriceCollectionService(repository, deribit_client).collect(Ticker.BTC_USD)
    repository.add.assert_not_awaited()


async def test_collection_does_not_save_on_upstream_failure(repository, deribit_client):
    deribit_client.get_index_price.side_effect = DeribitTemporaryError("unavailable")
    with pytest.raises(DeribitTemporaryError):
        await PriceCollectionService(repository, deribit_client).collect(Ticker.BTC_USD)
    repository.add.assert_not_awaited()


async def test_collection_rejects_mismatched_ticker(repository, deribit_client):
    deribit_client.get_index_price.return_value = PriceObservation(
        Ticker.ETH_USD, Decimal("100"), 1796083201
    )
    with pytest.raises(DeribitInvalidResponse, match="ticker"):
        await PriceCollectionService(repository, deribit_client).collect(Ticker.BTC_USD)
    repository.add.assert_not_awaited()


@pytest.mark.parametrize("day", [date(2026, 12, 1), date(2024, 2, 29), date(9999, 12, 31)])
async def test_date_filter_uses_half_open_utc_interval(repository, day):
    repository.list_by_ticker.return_value = []
    result = await PriceService(repository).prices_by_date(Ticker.BTC_USD, day)
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    repository.list_by_ticker.assert_awaited_once_with(
        Ticker.BTC_USD, start=start, end=start + 86400
    )
    assert result == []
