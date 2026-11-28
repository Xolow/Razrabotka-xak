from celery import Celery
from kombu import Exchange, Queue

from .config import QUEUE, settings

TASK_NAME = "studentclub.import.workbook"

celery_app = Celery("studentclub.import", broker=settings.rabbitmq_url, backend=settings.redis_url)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    task_queues=[
        Queue(
            QUEUE,
            Exchange(QUEUE, type="direct", durable=True),
            routing_key=QUEUE,
            durable=True,
        )
    ],
    task_default_queue=QUEUE,
    task_default_routing_key=QUEUE,
    broker_transport_options={"confirm_publish": True},
    broker_connection_timeout=settings.request_timeout,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_soft_time_limit=1740,
    task_time_limit=1800,
    result_expires=3600,
    worker_prefetch_multiplier=1,
)
