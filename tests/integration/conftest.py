import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from uuid import uuid4

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app


def migration_config(database_url: str) -> Config:
    config = Config("alembic.ini")
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session")
def database_factory():
    configured_url = os.getenv("TEST_DATABASE_URL")
    if not configured_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    admin_url = make_url(configured_url)
    if admin_url.drivername != "postgresql+psycopg":
        pytest.fail("TEST_DATABASE_URL must use postgresql+psycopg")
    conninfo = admin_url.set(drivername="postgresql").render_as_string(hide_password=False)

    @contextmanager
    def new_database() -> Iterator[str]:
        # A generated name keeps test DDL away from the database specified by the caller.
        name = f"dpt_test_{uuid4().hex}"
        with psycopg.connect(conninfo, autocommit=True, connect_timeout=5) as connection:
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield admin_url.set(database=name).render_as_string(hide_password=False)
        finally:
            with psycopg.connect(conninfo, autocommit=True, connect_timeout=5) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
                )

    return new_database


@pytest.fixture(scope="session")
def migrated_database_url(database_factory) -> Iterator[str]:
    with database_factory() as url:
        command.upgrade(migration_config(url), "head")
        yield url


@pytest.fixture
async def database(migrated_database_url) -> AsyncIterator[Database]:
    settings = Settings(_env_file=None, database_url=migrated_database_url)
    database = Database(settings)
    try:
        async with database.session() as session, session.begin():
            await session.execute(text("TRUNCATE TABLE prices RESTART IDENTITY"))
        yield database
    finally:
        await database.close()


@pytest.fixture
async def session(database) -> AsyncIterator[AsyncSession]:
    async with database.session() as session:
        yield session


@pytest.fixture
async def api_client(database, migrated_database_url) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(Settings(_env_file=None, database_url=migrated_database_url))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
