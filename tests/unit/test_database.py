from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import Database


async def test_session_rolls_back_and_closes_on_failure(settings):
    database = Database(settings)
    session = AsyncMock(spec=AsyncSession)
    session.__aenter__.return_value = session
    database._sessions = Mock(return_value=session)
    try:
        with pytest.raises(RuntimeError, match="failed"):
            async with database.session():
                raise RuntimeError("failed")
        session.rollback.assert_awaited_once()
        session.__aexit__.assert_awaited_once()
    finally:
        await database.close()
