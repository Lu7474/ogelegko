from unittest.mock import patch

from django.test import TestCase

from ..models import CatalogTask, Task
from ..parsers import sdamgia

URL = "https://math-oge.sdamgia.ru/test?id=1"


class FailedDownloadTests(TestCase):
    """One task of the variant cannot be downloaded."""

    def setUp(self):
        self.failing = {"777"}

        def parse_problem(parser, problem_id, base_url, task_number):
            if problem_id in self.failing:
                raise sdamgia.ParserError("503")
            return {
                "number": task_number,
                "text": "ok",
                "correct_answer": "5",
                "image_data": None,
                "source_id": problem_id,
            }

        for name, replacement in (
            ("_get_problem_ids_from_variant", lambda parser, url: [("1", "777"), ("2", "888")]),
            ("_parse_problem", parse_problem),
        ):
            patcher = patch.object(sdamgia.SdamgiaParser, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_catalog_import_does_not_save_failed_task(self):
        added, errors = sdamgia.import_variant_to_catalog(URL)

        self.assertEqual(added, 1)
        self.assertEqual(list(CatalogTask.objects.values_list("sdamgia_id", flat=True)), ["888"])
        self.assertEqual(len(errors), 1)
        self.assertIn("№1 (ID 777)", errors[0])

    def test_catalog_reimport_downloads_the_failed_task(self):
        sdamgia.import_variant_to_catalog(URL)
        self.failing.clear()

        added, _errors = sdamgia.import_variant_to_catalog(URL)

        self.assertEqual(added, 1)
        self.assertEqual(CatalogTask.objects.get(sdamgia_id="777").text, "ok")

    def test_variant_with_failed_task_is_hidden_and_reported(self):
        variant, errors = sdamgia.import_variant_from_sdamgia(URL)

        self.assertFalse(variant.is_active)
        # the placeholder keeps the number so the teacher can fill it in
        self.assertEqual(Task.objects.filter(variant=variant).count(), 2)
        self.assertTrue(any("не загрузились задания №1" in e.lower() for e in errors), errors)

    def test_variant_without_failures_stays_active(self):
        self.failing.clear()

        variant, errors = sdamgia.import_variant_from_sdamgia(URL)

        self.assertTrue(variant.is_active)
        self.assertEqual(errors, [])
