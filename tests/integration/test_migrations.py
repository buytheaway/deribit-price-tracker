from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import BigInteger, Numeric, create_engine, inspect, text
from sqlalchemy.exc import DataError, IntegrityError

from tests.integration.conftest import migration_config

pytestmark = pytest.mark.integration


def test_upgrade_schema_matches_models_and_downgrade(database_factory):
    with database_factory() as url:
        config = migration_config(url)
        command.upgrade(config, "head")
        engine = create_engine(url)
        try:
            inspector = inspect(engine)
            columns = {column["name"]: column for column in inspector.get_columns("prices")}
            assert set(columns) == {"id", "ticker", "price", "timestamp"}
            assert isinstance(columns["id"]["type"], BigInteger)
            assert isinstance(columns["timestamp"]["type"], BigInteger)
            assert isinstance(columns["price"]["type"], Numeric)
            assert columns["price"]["type"].precision == 20
            assert columns["price"]["type"].scale == 8
            assert all(not column["nullable"] for column in columns.values())
            assert inspector.get_pk_constraint("prices")["constrained_columns"] == ["id"]
            assert any(
                index["column_names"] == ["ticker", "timestamp"]
                for index in inspector.get_indexes("prices")
            )
            assert len(inspector.get_check_constraints("prices")) == 3
            command.check(config)
            command.upgrade(config, "head")  # A second startup does not recreate the table.
            command.downgrade(config, "base")
            assert not inspect(engine).has_table("prices")
            command.upgrade(config, "head")
            assert inspect(engine).has_table("prices")
        finally:
            engine.dispose()


@pytest.mark.parametrize(
    ("ticker", "price", "timestamp"),
    [
        ("doge_usd", "1", 1),
        ("btc_usd", "0", 1),
        ("btc_usd", "-1", 1),
        ("btc_usd", "NaN", 1),
        ("btc_usd", "1000000000000", 1),
        ("btc_usd", "1", -1),
    ],
)
async def test_database_rejects_invalid_rows(session, ticker, price, timestamp):
    with pytest.raises((IntegrityError, DataError)):
        async with session.begin():
            await session.execute(
                text("INSERT INTO prices (ticker, price, timestamp) VALUES (:ticker, :price, :ts)"),
                {"ticker": ticker, "price": Decimal(price), "ts": timestamp},
            )
