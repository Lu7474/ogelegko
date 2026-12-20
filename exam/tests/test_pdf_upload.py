"""A rejected upload must not leave files on the server."""

import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from ..models import CatalogImportSession, ExamType


class RejectedPdfUploadTests(TestCase):
    def test_accepted_files_are_removed_when_one_file_is_rejected(self):
        User.objects.create_user("admin_up", password="pass", is_staff=True)
        self.client.login(username="admin_up", password="pass")
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        files = [
            SimpleUploadedFile("first.pdf", b"%PDF-1.4"),
            SimpleUploadedFile("notes.txt", b"text"),
            SimpleUploadedFile("second.pdf", b"%PDF-1.4"),
        ]

        with override_settings(MEDIA_ROOT=media.name):
            resp = self.client.post(
                "/admin/catalog/import-pdf/", {"exam_type": ExamType.OGE, "pdf_files": files}
            )

        self.assertContains(resp, "не является PDF")
        self.assertEqual([p for p in Path(media.name).rglob("*") if p.is_file()], [])
        self.assertFalse(CatalogImportSession.objects.exists())
