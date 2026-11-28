import asyncio
import logging
from uuid import UUID

from billiard.exceptions import SoftTimeLimitExceeded
from sqlalchemy.exc import SQLAlchemyError

from .celery_app import TASK_NAME, celery_app
from .jobs import fail_job, run_job
from .processing import UpstreamUnavailable

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name=TASK_NAME, max_retries=5)
def process_workbook(task, job_id: str):
    identity = UUID(job_id)
    try:
        return asyncio.run(run_job(identity))
    except (UpstreamUnavailable, SQLAlchemyError, OSError, SoftTimeLimitExceeded) as exc:
        if task.request.retries < task.max_retries:
            raise task.retry(countdown=min(60, 2 ** (task.request.retries + 1))) from exc
        asyncio.run(fail_job(identity, "Сервис временно недоступен. Импорт можно повторить"))
        return "failed"
    except Exception:  # noqa: BLE001 - record an unexpected worker failure without logging PII
        logger.error("Unhandled error processing import job %s", identity)
        asyncio.run(fail_job(identity, "Обработка прервана. Импорт можно повторить"))
        return "failed"
