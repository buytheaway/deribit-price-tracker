import asyncio
import logging
import random
import sys

from celery import Task
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.clients.deribit import DeribitClient, DeribitError, DeribitTemporaryError
from app.core.config import Settings
from app.core.types import Ticker
from app.db.session import Database
from app.models.price import Price
from app.repositories.price import PriceRepository
from app.services.price import PriceCollectionService
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


async def collect_price(ticker: Ticker, settings: Settings) -> Price:
    database = Database(settings, pooled=False)
    try:
        async with DeribitClient(
            str(settings.deribit_base_url), settings.deribit_timeout_seconds
        ) as client:
            async with database.session() as session, session.begin():
                service = PriceCollectionService(PriceRepository(session), client)
                record = await service.collect(ticker)
            # The transaction has committed before reporting success.
            return record
    finally:
        await database.close()


def _is_transient_database_error(exc: DBAPIError) -> bool:
    sqlstate = getattr(exc.orig, "sqlstate", None)
    return bool(
        exc.connection_invalidated
        or (sqlstate and sqlstate.startswith("08"))
        or sqlstate in {"40001", "40P01", "53300", "57P01", "57P02", "57P03"}
    )


@celery_app.task(bind=True, name="prices.fetch", max_retries=3)
def fetch_price(self: Task, ticker: str) -> None:
    validated_ticker = Ticker(ticker)
    context = {"ticker": ticker, "task_id": self.request.id, "retry": self.request.retries}
    try:
        record = asyncio.run(
            collect_price(validated_ticker, Settings()),
            loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
        )
    except (DeribitTemporaryError, DBAPIError) as exc:
        if isinstance(exc, DBAPIError) and not _is_transient_database_error(exc):
            logger.exception("price_collection_failed", extra=context)
            raise
        logger.warning(
            "price_collection_retry",
            extra={**context, "error_type": type(exc).__name__},
        )
        countdown = random.uniform(1, min(5 * 2**self.request.retries, 30))  # noqa: S311
        raise self.retry(exc=exc, countdown=countdown) from exc
    except (DeribitError, SQLAlchemyError):
        logger.exception("price_collection_failed", extra=context)
        raise
    logger.info(
        "price_collected",
        extra={**context, "price": str(record.price), "timestamp": record.timestamp},
    )
