"""An import that crashed must not stay "running" in the history."""

from unittest.mock import patch

from django.db import connection
from django.test import TestCase

from ..models import CatalogImportSession
from ..parsers import sdamgia
from ..views.admin_catalog import _run_catalog_import_job


class CrashedImportTests(TestCase):
    def test_crashed_import_is_marked_as_failed(self):
        with (
            patch.object(sdamgia, "import_variant_to_catalog", side_effect=RuntimeError("boom")),
            patch.object(connection, "close"),  # the job closes the connection of its own thread
        ):
            _run_catalog_import_job("job", "https://math-oge.sdamgia.ru/test?id=1")

        session = CatalogImportSession.objects.get()
        self.assertEqual(session.status, "error")
        self.assertEqual(session.notes, "boom")
