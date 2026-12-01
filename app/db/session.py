from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings


class Database:
    """Created by a lifespan/task; construction itself does not open a connection."""

    def __init__(self, settings: Settings, *, pooled: bool = True) -> None:
        pool_options = {"pool_size": 5, "max_overflow": 5, "pool_timeout": 5} if pooled else {}
        self.engine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,
            **({} if pooled else {"poolclass": NullPool}),
            **pool_options,
            connect_args={
                "connect_timeout": settings.db_connect_timeout_seconds,
                "options": f"-c statement_timeout={settings.db_statement_timeout_ms}",
            },
            hide_parameters=True,
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._sessions() as session:
            try:
                yield session
            except BaseException:
                await session.rollback()
                raise

    async def close(self) -> None:
        await self.engine.dispose()
