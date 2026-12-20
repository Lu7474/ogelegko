"""A picture that could not be copied, read or downloaded must leave a trace in the log."""

import tempfile
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from ..models import (
    CatalogImportSession,
    CatalogTask,
    CatalogTaskImage,
    ExamType,
    Task,
    TaskSource,
    Variant,
)
from ..parsers import fipi, pdf
from ..services.docx_builder import build_variant_docx
from ..services.variant_archive import export_variants_to_zip


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class LostPictureLoggingTests(TestCase):
    def test_auto_generated_variant(self):
        User.objects.create_user("teacher", password="pass", is_staff=True)
        admin = Client()
        admin.login(username="teacher", password="pass")
        for number in range(1, 19):
            task = CatalogTask.objects.create(
                task_number=number, exam_type=ExamType.EGE_PROFILE, text="t", correct_answer="1"
            )
        task.image = "catalog/missing.png"
        task.save()
        CatalogTaskImage.objects.create(task=task, image="catalog/missing_extra.png")

        with self.assertLogs("exam.views.admin_catalog", "WARNING") as logs:
            admin.post(
                "/admin/variants/auto-generate/",
                {"variant_number": "auto", "exam_type": ExamType.EGE_PROFILE, "strategy": "latest"},
            )

        self.assertEqual(len(logs.records), 2)

    def test_archive_export(self):
        variant = Variant.objects.create(number="v", exam_type=ExamType.OGE)
        Task.objects.create(variant=variant, number="1", correct_answer="1", image="tasks/missing.png")

        with self.assertLogs("exam.services.variant_archive", "WARNING"):
            export_variants_to_zip(Variant.objects.filter(id=variant.id))

    def test_printed_variant(self):
        variant = Variant.objects.create(number="v", exam_type=ExamType.OGE)
        Task.objects.create(
            variant=variant, number="1", correct_answer="1", text='a <img src="/media/missing.png">'
        )

        with self.assertLogs("exam.services.docx_builder", "WARNING"):
            build_variant_docx(variant, include_answers=False)

    def test_fipi_import(self):
        session = CatalogImportSession.objects.create(source=TaskSource.FIPI)
        page = [
            {
                "guid": "g",
                "html": "text",
                "inline_image_urls": ["https://oge.fipi.ru/a.png"],
                "popup_image_urls": ["https://oge.fipi.ru/b.png"],
                "image_urls": [],
                "theme": "",
            }
        ]
        http = MagicMock()
        http.get.side_effect = OSError("boom")

        with (
            patch.object(fipi, "_get", return_value="setQCount(1)"),
            patch.object(fipi, "_parse_page", return_value=page),
            patch.object(fipi.requests, "Session", return_value=http),
            patch.object(fipi.time, "sleep"),
            self.assertLogs("exam.parsers.fipi", "WARNING") as logs,
        ):
            fipi.import_fipi_to_catalog("proj", ExamType.OGE, "", session.id)

        self.assertEqual(len(logs.records), 2)

    def test_pdf_parsing(self):
        broken = MagicMock()
        broken.extract_tables.side_effect = ValueError("boom")
        broken.__getitem__.side_effect = ValueError("boom")

        with self.assertLogs("exam.parsers.pdf", "WARNING") as logs:
            pdf._pdf_extract_tables_html(broken)
            pdf._pdf_extract_embedded_images(broken, 0)
            pdf._pdf_render_page(broken, 0)

        self.assertEqual(len(logs.records), 3)
