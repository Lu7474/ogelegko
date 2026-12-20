"""Splitting the text of a PDF into blocks and tasks, and the page-per-task import."""

import tempfile
from pathlib import Path

import fitz
from django.test import SimpleTestCase, TestCase, override_settings

from ..models import CatalogImportSession, CatalogTask, ExamType, TaskSource
from ..parsers import pdf


class NumberTests(SimpleTestCase):
    def test_range_and_single_number_in_the_file_name(self):
        self.assertEqual(pdf._pdf_parse_task_numbers("Задания №01-05.pdf"), [1, 2, 3, 4, 5])
        self.assertEqual(pdf._pdf_parse_task_numbers("№15.pdf"), [15])


class TextTests(SimpleTestCase):
    def test_tasks_are_split_by_their_numbers(self):
        text = "\n1. Первое.\nОтвет: ______.\n2. (ОБЗ) Второе."

        self.assertEqual(pdf._pdf_extract_numbered_tasks(text), ["Первое.", "Второе."])

    def test_missing_number_keeps_its_place(self):
        self.assertEqual(pdf._pdf_extract_numbered_tasks("\n1. А.\n3. В."), ["А.", "", "В."])

    def test_text_without_numbers_is_one_task(self):
        self.assertEqual(pdf._pdf_extract_numbered_tasks("Просто задача"), ["Просто задача"])

    def test_common_condition_stands_before_the_first_task(self):
        context, tasks = pdf._pdf_split_context_and_tasks("Есть участок.\n1. Найдите площадь.")

        self.assertEqual((context, tasks), ("Есть участок.", ["Найдите площадь."]))

    def test_page_headers_are_removed_from_the_condition(self):
        self.assertEqual(pdf._pdf_clean_context("ОГЭ 2026\n12\nЕсть участок."), "Есть участок.")

    def test_blocks(self):
        text = "Вариант 1.\n1. А.\nВариант 2.\n1. Б."

        blocks = pdf._pdf_parse_blocks(text, [(0, "Вариант 1. ..."), (1, "Вариант 2. ...")])

        self.assertEqual(
            [(b["title"], b["tasks"], b["page_num"]) for b in blocks],
            [("Вариант 1.", ["А."], 0), ("Вариант 2.", ["Б."], 1)],
        )


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PagePerTaskTests(TestCase):
    def make_pdf(self, *pages):
        path = Path(tempfile.mkdtemp()) / "a.pdf"
        doc = fitz.open()
        for text in pages:
            doc.new_page().insert_text((72, 72), text)
        doc.save(path)
        doc.close()
        return path

    def test_every_page_becomes_a_task_with_its_snapshot(self):
        session = CatalogImportSession.objects.create(source=TaskSource.PRINT_SOLVE)

        added = pdf._process_pdf_universal(self.make_pdf("first", "second", "first"), ExamType.OGE, session)

        self.assertEqual(added, 2)  # the third page repeats the first one
        for task in CatalogTask.objects.all():
            self.assertIn("pdf_a_p", task.image.name)
            self.assertTrue(task.image.storage.exists(task.image.name))
            self.assertTrue(task.manual_grading)
