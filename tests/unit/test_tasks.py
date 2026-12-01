from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from celery.exceptions import Retry
from sqlalchemy.exc import DBAPIError

from app.clients.deribit import DeribitError, DeribitTemporaryError
from app.core.types import Ticker
from app.models.price import Price
from app.worker.celery_app import create_celery
from app.worker.tasks import fetch_price


@pytest.fixture
def collection():
    with patch("app.worker.tasks.collect_price", new_callable=AsyncMock) as collection:
        collection.return_value = Price(
            id=1, ticker="btc_usd", price=Decimal("100.12345678"), timestamp=1796083200
        )
        yield collection


def test_beat_has_independent_minute_tasks(settings):
    app = create_celery(settings)
    schedule = app.conf.beat_schedule
    assert len(schedule) == 2
    assert {entry["args"] for entry in schedule.values()} == {("btc_usd",), ("eth_usd",)}
    assert all(entry["schedule"] == 60 for entry in schedule.values())
    assert all(entry["options"]["expires"] == 55 for entry in schedule.values())


def test_task_runs_async_collection_and_logs_success(collection, caplog):
    with caplog.at_level("INFO"):
        assert fetch_price.run("btc_usd") is None
    assert collection.await_args.args[0] is Ticker.BTC_USD
    assert any(record.message == "price_collected" for record in caplog.records)


def test_transient_failure_requests_retry(collection):
    error = DeribitTemporaryError("unavailable")
    collection.side_effect = error
    with patch.object(fetch_price, "retry", side_effect=Retry()) as retry:
        with pytest.raises(Retry):
            fetch_price.run("btc_usd")
    assert retry.call_args.kwargs["exc"] is error
    assert 1 <= retry.call_args.kwargs["countdown"] <= 5
    assert fetch_price.max_retries == 3


def test_permanent_failure_is_not_retried(collection):
    collection.side_effect = DeribitError("HTTP 400")
    with patch.object(fetch_price, "retry") as retry:
        with pytest.raises(DeribitError):
            fetch_price.run("btc_usd")
    retry.assert_not_called()


def test_task_rejects_unsupported_ticker_before_collection(collection):
    with pytest.raises(ValueError):
        fetch_price.run("doge_usd")
    collection.assert_not_called()


def test_retry_budget_is_exhausted_after_three_retries(collection):
    collection.side_effect = DeribitTemporaryError("unavailable")
    result = fetch_price.apply(args=("btc_usd",), throw=False)
    assert result.failed()
    assert isinstance(result.result, DeribitTemporaryError)
    assert collection.await_count == 4


@pytest.mark.parametrize("sqlstate", ["40001", "40P01", "53300", "08006", "57P03"])
def test_transient_database_errors_are_retried(collection, sqlstate):
    collection.side_effect = DBAPIError("insert", {}, SimpleNamespace(sqlstate=sqlstate))
    with patch.object(fetch_price, "retry", side_effect=Retry()) as retry:
        with pytest.raises(Retry):
            fetch_price.run("btc_usd")
    retry.assert_called_once()


@pytest.mark.parametrize("sqlstate", ["23514", "28P01", None])
def test_permanent_or_unclassified_database_errors_are_not_retried(collection, sqlstate):
    collection.side_effect = DBAPIError("insert", {}, SimpleNamespace(sqlstate=sqlstate))
    with patch.object(fetch_price, "retry", new=Mock()) as retry:
        with pytest.raises(DBAPIError):
            fetch_price.run("btc_usd")
    retry.assert_not_called()
