"""Celery application shared by the dispatcher and the worker."""

from celery import Celery
from kombu import Queue

from .settings import rabbitmq_url

celery_app = Celery("price_control", broker=rabbitmq_url())
celery_app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_acks_on_failure_or_timeout=False,
    worker_prefetch_multiplier=1,
    task_default_queue="price_control",
    task_default_delivery_mode="persistent",
    task_queues=(Queue("price_control", durable=True),),
    task_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "confirm_publish": True,
        "max_retries": 1,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 0.5,
    },
)
