"""An import killed by a restart must not stay "running" for ever."""

import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from ..models import CatalogImportSession, ImportJob, TaskSource
from ..services import jobs


class InterruptedImportTests(TestCase):
    def setUp(self):
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="teacher", password="pass")
        self.session = CatalogImportSession.objects.create(source=TaskSource.FIPI, status="running")
        self.job_id = jobs.create_job(session=self.session, session_id=self.session.id, errors=[])

    def silent_for(self, minutes):
        ImportJob.objects.filter(id=self.job_id).update(
            updated_at=timezone.now() - timedelta(minutes=minutes)
        )

    def test_silent_job_is_shown_as_interrupted(self):
        self.silent_for(3)

        status = jobs.read_job(self.job_id)

        self.assertEqual(status["status"], "error")
        self.assertEqual(status["errors"], [jobs.INTERRUPTED])
        self.session.refresh_from_db()
        self.assertEqual((self.session.status, self.session.notes), ("error", jobs.INTERRUPTED))

    def test_progress_made_before_the_interruption_is_shown(self):
        CatalogImportSession.objects.update(tasks_added=5, tasks_skipped=1, tasks_duplicate=2)
        self.silent_for(3)

        status = self.client.get(f"/admin/catalog/import-fipi/{self.job_id}/status/?json=1").json()

        self.assertEqual(
            [status[key] for key in ("status", "added", "skipped", "duplicate")], ["error", 5, 1, 2]
        )

    def test_living_job_keeps_running(self):
        self.silent_for(1)

        self.assertEqual(jobs.read_job(self.job_id)["status"], "running")

    def test_history_page_does_not_wait_for_the_status_page(self):
        self.silent_for(3)

        self.client.get("/admin/catalog/imports/")

        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "error")

    def test_old_entry_without_a_job(self):
        ImportJob.objects.all().delete()
        CatalogImportSession.objects.update(created_at=timezone.now() - timedelta(days=2))

        jobs.expire_stale_jobs()

        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "error")

    def test_old_entry_with_a_living_job(self):
        CatalogImportSession.objects.update(created_at=timezone.now() - timedelta(days=2))

        jobs.expire_stale_jobs()

        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "running")


class HeartbeatTests(TransactionTestCase):
    """A real second thread and connection, so no wrapping transaction."""

    def test_running_job_reports_itself(self):
        job_id = jobs.create_job()
        started = timezone.now() - timedelta(hours=1)
        ImportJob.objects.filter(id=job_id).update(updated_at=started)
        seen = []

        def work():
            for _ in range(200):
                time.sleep(0.02)
                seen.append(ImportJob.objects.get(id=job_id).updated_at)
                if seen[-1] > started:
                    return

        with patch.object(jobs, "HEARTBEAT_SECONDS", 0.05):
            jobs._run(job_id, work, ())

        self.assertGreater(seen[-1], started)
