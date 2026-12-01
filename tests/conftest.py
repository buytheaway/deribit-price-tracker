import asyncio
import sys

import pytest

from app.core.config import Settings


def pytest_asyncio_loop_factories():
    # psycopg async connections need a selector loop on Windows.
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://tracker:test@localhost:5432/prices_test",
        redis_url="redis://localhost:6379/0",
    )
