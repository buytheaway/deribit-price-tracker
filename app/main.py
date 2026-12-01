from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.prices import router
from app.core.config import Settings
from app.core.logging import configure_logging
from app.db.session import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime_settings = settings or Settings()
        configure_logging(runtime_settings.log_level)
        database = Database(runtime_settings)
        app.state.database = database
        try:
            yield
        finally:
            await database.close()

    app = FastAPI(
        title="Deribit Price Tracker",
        version="1.0.0",
        description=(
            "BTC/ETH index price history. Prices are decimal strings with 8 decimal places."
        ),
        lifespan=lifespan,
    )
    app.include_router(router)

    @app.get("/health", tags=["health"], response_model=dict[str, str])
    async def health() -> dict[str, str]:
        try:
            async with app.state.database.session() as session:
                await session.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError) as exc:
            raise HTTPException(status_code=503, detail="Database unavailable") from exc
        return {"status": "ok"}

    return app


app = create_app()
