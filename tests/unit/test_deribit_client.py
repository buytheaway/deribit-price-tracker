from decimal import Decimal
from unittest.mock import patch

import aiohttp
import pytest
from aioresponses import aioresponses

from app.clients.deribit import (
    DeribitClient,
    DeribitError,
    DeribitInvalidResponse,
    DeribitTemporaryError,
)
from app.core.types import Ticker

BASE_URL = "https://www.deribit.com/api/v2"
URL = f"{BASE_URL}/public/get_index_price?index_name=btc_usd"


@pytest.fixture
def http_mock():
    with aioresponses() as mocked:
        yield mocked


async def test_reads_index_price_without_float_and_records_receipt_time(http_mock):
    http_mock.get(
        URL,
        body='{"jsonrpc":"2.0","result":{"index_price":12345.123456789123456789,'
        '"estimated_delivery_price":99999}}',
    )
    with patch("app.clients.deribit.time.time", return_value=1796083200.99):
        async with DeribitClient(BASE_URL) as client:
            result = await client.get_index_price(Ticker.BTC_USD)
    assert result.price == Decimal("12345.123456789123456789")
    assert result.timestamp == 1796083200
    assert result.ticker is Ticker.BTC_USD
    http_mock.assert_called_once()


@pytest.mark.parametrize("ticker", list(Ticker))
async def test_supported_tickers_use_index_name_query(http_mock, ticker):
    http_mock.get(
        f"{BASE_URL}/public/get_index_price?index_name={ticker.value}",
        body='{"jsonrpc":"2.0","result":{"index_price":100}}',
    )
    async with DeribitClient(BASE_URL) as client:
        result = await client.get_index_price(ticker)
    assert result.price == Decimal("100")
    assert isinstance(result.price, Decimal)
    assert result.ticker is ticker


@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504])
async def test_transient_http_errors(http_mock, status):
    http_mock.get(URL, status=status)
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(DeribitTemporaryError, match=str(status)):
            await client.get_index_price(Ticker.BTC_USD)


@pytest.mark.parametrize("status", [301, 400, 401, 403, 404])
async def test_permanent_http_errors_are_not_retryable(http_mock, status):
    http_mock.get(URL, status=status)
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(DeribitError) as raised:
            await client.get_index_price(Ticker.BTC_USD)
    assert not isinstance(raised.value, DeribitTemporaryError)


@pytest.mark.parametrize("code", [10028, 10040, 10041, 11051, 11094, 13028])
async def test_transient_rpc_errors(http_mock, code):
    http_mock.get(URL, payload={"jsonrpc": "2.0", "error": {"code": code, "message": "retry"}})
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(DeribitTemporaryError, match=str(code)):
            await client.get_index_price(Ticker.BTC_USD)


async def test_unknown_rpc_error_is_permanent(http_mock):
    http_mock.get(URL, payload={"jsonrpc": "2.0", "error": {"code": -32602}})
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(DeribitError) as raised:
            await client.get_index_price(Ticker.BTC_USD)
    assert not isinstance(raised.value, DeribitTemporaryError)


@pytest.mark.parametrize(
    "exception",
    [TimeoutError(), aiohttp.ServerDisconnectedError(), aiohttp.ClientPayloadError()],
)
async def test_transport_failures_are_transient(http_mock, exception):
    http_mock.get(URL, exception=exception)
    async with DeribitClient(BASE_URL, timeout_seconds=1) as client:
        with pytest.raises(DeribitTemporaryError):
            await client.get_index_price(Ticker.BTC_USD)


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        "null",
        "{}",
        '{"jsonrpc":"1.0","result":{"index_price":1}}',
        '{"jsonrpc":"2.0","result":null}',
        '{"jsonrpc":"2.0","result":[]}',
        '{"jsonrpc":"2.0","result":{"estimated_delivery_price":123}}',
        '{"jsonrpc":"2.0","result":{"index_price":true}}',
        '{"jsonrpc":"2.0","result":{"index_price":"123.1"}}',
        '{"jsonrpc":"2.0","result":{"index_price":null}}',
        '{"jsonrpc":"2.0","result":{"index_price":0}}',
        '{"jsonrpc":"2.0","result":{"index_price":-1}}',
        '{"jsonrpc":"2.0","result":{"index_price":1000000000000}}',
        '{"jsonrpc":"2.0","result":{"index_price":NaN}}',
        '{"jsonrpc":"2.0","result":{"index_price":Infinity}}',
        '{"jsonrpc":"2.0","error":null}',
        '{"jsonrpc":"2.0","error":{"code":true}}',
    ],
)
async def test_invalid_payloads_are_rejected(http_mock, body):
    http_mock.get(URL, body=body)
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(DeribitInvalidResponse):
            await client.get_index_price(Ticker.BTC_USD)


async def test_session_is_closed_after_error(http_mock):
    http_mock.get(URL, status=503)
    with pytest.raises(DeribitTemporaryError):
        async with DeribitClient(BASE_URL) as client:
            session = client._session
            await client.get_index_price(Ticker.BTC_USD)
    assert session.closed
    assert client._session is None


async def test_client_requires_context_manager():
    with pytest.raises(RuntimeError, match="context manager"):
        await DeribitClient(BASE_URL).get_index_price(Ticker.BTC_USD)


async def test_invalid_ticker_is_rejected_before_request():
    async with DeribitClient(BASE_URL) as client:
        with pytest.raises(ValueError):
            await client.get_index_price("doge_usd")
