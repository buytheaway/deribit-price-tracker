from celery import Celery
from celery.signals import setup_logging

from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.types import Ticker


def create_celery(settings: Settings) -> Celery:
    application = Celery(
        "deribit_price_tracker", broker=settings.redis_url, include=["app.worker.tasks"]
    )
    application.conf.update(
        timezone="UTC",
        enable_utc=True,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_ignore_result=True,
        task_acks_late=True,
        # Celery 5.7 bounds worker-loss redeliveries using the same task retry budget.
        task_retry_on_worker_lost=True,
        task_reject_on_worker_lost=False,
        task_default_retry_delay=5,
        task_soft_time_limit=45,
        task_time_limit=50,
        worker_prefetch_multiplier=1,
        worker_hijack_root_logger=False,
        broker_connection_timeout=5,
        broker_connection_retry_on_startup=True,
        broker_connection_max_retries=10,
        broker_transport_options={"visibility_timeout": 300, "socket_timeout": 5},
        beat_schedule={
            f"fetch-{ticker.value}-every-minute": {
                "task": "prices.fetch",
                "schedule": 60.0,
                "args": (ticker.value,),
                "options": {"expires": 55},
            }
            for ticker in Ticker
        },
    )
    return application


@setup_logging.connect
def setup_celery_logging(**kwargs: object) -> None:
    configure_logging(Settings().log_level)


# Celery CLI and its task registry require an importable framework instance.
# No engine, database connection or HTTP session is created at import time.
celery_app = create_celery(Settings())
