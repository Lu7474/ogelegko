"""The status of a background import is kept in the database, so clearing the cache loses nothing."""

import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from ..models import CatalogImportSession, ExamType, ImportJob
from ..parsers import fipi, pdf, sdamgia
from ..services.jobs import create_job, read_job
from ..views import admin_catalog, admin_variants


class _Thread:
    """Stands in for threading.Thread: the test runs the job itself."""

    started = []

    def __init__(self, target, args, daemon):
        self.job = (target, args)

    def start(self):
        _Thread.started.append(self.job)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ImportJobStatusTests(TestCase):
    def setUp(self):
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="teacher", password="pass")
        _Thread.started = []
        for module in (admin_catalog, admin_variants):
            patcher = patch.object(module.threading, "Thread", _Thread)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(connection, "close")  # a job closes the connection of its own thread
        patcher.start()
        self.addCleanup(patcher.stop)

    def status(self, url):
        cache.clear()
        return self.client.get(url + "?json=1").json()

    def run_job(self):
        target, args = _Thread.started.pop()
        target(*args)

    def test_variant_import(self):
        response = self.client.post("/admin/variants/import/", {"url": "https://math-oge.sdamgia.ru/?id=1"})
        url = response["Location"]
        self.assertEqual(self.status(url), {"status": "running", "variant_id": None, "errors": []})

        with patch.object(sdamgia, "import_variant_from_sdamgia", return_value=(None, ["no tasks"])):
            self.run_job()

        self.assertEqual(self.status(url), {"status": "done", "variant_id": None, "errors": ["no tasks"]})

    def test_catalog_import(self):
        response = self.client.post(
            "/admin/catalog/import/", {"url": "https://math-oge.sdamgia.ru/test?id=1"}
        )
        url = response["Location"]
        self.assertEqual(self.status(url)["status"], "running")

        with patch.object(sdamgia, "import_variant_to_catalog", return_value=(3, [])):
            self.run_job()

        session = CatalogImportSession.objects.get()
        self.assertEqual(
            self.status(url), {"status": "done", "added": 3, "errors": [], "session_id": session.id}
        )
        self.assertEqual(ImportJob.objects.get().session, session)

    def test_fipi_import(self):
        response = self.client.post(
            "/admin/catalog/import-fipi/start/", {"proj": "A" * 32, "exam_type": ExamType.OGE}
        )
        url = response.json()["redirect"]
        self.assertEqual(self.status(url)["status"], "running")

        with patch.object(fipi, "import_fipi_to_catalog"):
            self.run_job()

        self.assertEqual(self.status(url)["status"], "done")

    def test_pdf_import(self):
        response = self.client.post(
            "/admin/catalog/import-pdf/",
            {"exam_type": ExamType.OGE, "pdf_files": SimpleUploadedFile("a.pdf", b"%PDF-1.4")},
        )
        url = response["Location"]
        self.assertEqual(self.status(url)["status"], "running")

        with patch.object(pdf, "_process_pdf_print_solve", return_value=(2, 0, 0, 0)):
            self.run_job()

        status = self.status(url)
        self.assertEqual((status["status"], status["added"]), ("done", 2))

    def test_unknown_job(self):
        status = self.status("/admin/variants/import/no-such-job/status/")

        self.assertEqual(status["status"], "unknown")

    def test_old_jobs_are_removed(self):
        old = create_job()
        ImportJob.objects.filter(id=old).update(updated_at=timezone.now() - timedelta(days=8))

        create_job()

        self.assertIsNone(read_job(old))
