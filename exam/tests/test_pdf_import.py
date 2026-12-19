import tempfile
from pathlib import Path

import fitz
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings

from ..models import CatalogImportSession, ExamType, Task, TaskSource
from ..parsers.pdf import _process_pdf_print_solve


# in-memory storage: the test must not write to media/ or upload to Cloudinary
@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class PdfVariantImportTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pdf_path = Path(folder.name) / "sample.pdf"

        document = fitz.open()
        page = document.new_page()
        lines = ["Plan of the plot", "1. First task", "2. Second task", "3. Third task"]
        for row, line in enumerate(lines):
            page.insert_text((40, 40 + row * 22), line)
        document.save(str(self.pdf_path))
        document.close()

    def test_every_task_points_to_the_saved_context_image(self):
        session = CatalogImportSession.objects.create(source=TaskSource.PRINT_SOLVE, url="sample.pdf")

        _process_pdf_print_solve(self.pdf_path, ExamType.OGE, False, True, session)

        paths = [task.shared_context_image.name for task in Task.objects.order_by("id")]
        self.assertEqual(len(paths), 3)
        self.assertEqual(len(set(paths)), 1)
        self.assertTrue(default_storage.exists(paths[0]), paths[0])
