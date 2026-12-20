"""Background imports: the status that their pages show is kept in the database."""

import logging
import uuid
from datetime import timedelta

from django.utils import timezone

from ..models import ImportJob

logger = logging.getLogger(__name__)

JOB_LIFETIME = timedelta(days=7)


def create_job(session=None, **data) -> str:
    ImportJob.objects.filter(updated_at__lt=timezone.now() - JOB_LIFETIME).delete()
    return ImportJob.objects.create(id=str(uuid.uuid4()), session=session, data=data).id


def attach_session(job_id, session):
    ImportJob.objects.filter(id=job_id).update(session=session, updated_at=timezone.now())


def finish_job(job_id, status, **data):
    # never raises: it is also called from the handlers of a failed import
    try:
        ImportJob.objects.filter(id=job_id).update(status=status, data=data, updated_at=timezone.now())
    except Exception:
        logger.exception("Не удалось сохранить статус задачи %s", job_id)


def read_job(job_id) -> dict | None:
    job = ImportJob.objects.filter(id=job_id).first()
    return {"status": job.status, **job.data} if job else None
