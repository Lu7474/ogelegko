"""Background imports: the status that their pages show is kept in the database."""

import logging
import threading
import uuid
from datetime import timedelta

from django.db import connection
from django.utils import timezone

from ..models import CatalogImportSession, ImportJob

logger = logging.getLogger(__name__)

JOB_LIFETIME = timedelta(days=7)

# A restart or a deploy kills the import threads without a word, so a living job
# reports itself, and one that stays silent is shown as interrupted
HEARTBEAT_SECONDS = 20
STALE_AFTER = timedelta(minutes=2)
INTERRUPTED = "Импорт прерван: сайт перезапустили или процесс упал. Запустите его заново."


class _Heartbeat(threading.Thread):
    def __init__(self, job_id):
        super().__init__(daemon=True)
        self.job_id = job_id
        self.stopped = threading.Event()

    def run(self):
        try:
            while not self.stopped.wait(HEARTBEAT_SECONDS):
                try:
                    ImportJob.objects.filter(id=self.job_id, status="running").update(
                        updated_at=timezone.now()
                    )
                except Exception as e:  # a busy database: the next beat will do
                    logger.warning("Задача %s не отметилась: %s", self.job_id, e)
        finally:
            connection.close()


def _run(job_id, target, args):
    heartbeat = _Heartbeat(job_id)
    heartbeat.start()
    try:
        target(*args)
    finally:
        heartbeat.stopped.set()
        heartbeat.join()


def start_job(job_id, target, *args):
    """Runs target(*args) in the background on behalf of the job."""
    threading.Thread(target=_run, args=(job_id, target, args), daemon=True).start()


def expire_stale_jobs():
    """Marks the imports whose process is gone."""
    limit = timezone.now() - STALE_AFTER
    for job in ImportJob.objects.filter(status="running", updated_at__lt=limit):
        data = {**job.data, "errors": [*job.data.get("errors", []), INTERRUPTED], "error": INTERRUPTED}
        stale = ImportJob.objects.filter(id=job.id, status="running", updated_at__lt=limit)
        if stale.update(status="error", data=data) and job.session_id:
            CatalogImportSession.objects.filter(id=job.session_id, status="running").update(
                status="error", notes=INTERRUPTED
            )
    # history entries whose job is already removed, or that are older than the jobs table
    CatalogImportSession.objects.filter(
        status="running", created_at__lt=timezone.now() - timedelta(days=1)
    ).exclude(jobs__status="running").update(status="error", notes=INTERRUPTED)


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
    expire_stale_jobs()
    job = ImportJob.objects.filter(id=job_id).first()
    return {"status": job.status, **job.data} if job else None
