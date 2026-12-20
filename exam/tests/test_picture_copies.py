"""Our copies of task pictures, and the СдамГИА markup that broke the import."""

import io
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from ..models import CatalogTask, ExamType, Task, Variant
from ..parsers import sdamgia
from ..services import task_pictures
from ..services.task_pictures import localize_pictures, media_name
from ..services.variant_archive import export_variants_to_zip, import_variants_from_zip

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
REMOTE = "https://math-oge.sdamgia.ru/get_file?id=5"


class FakeSession:
    def __init__(self, content=SVG, content_type="image/svg+xml", status=200):
        self.response = SimpleNamespace(
            status_code=status, headers={"Content-Type": content_type}, content=content
        )
        self.asked = []

    def get(self, address, **kwargs):
        self.asked.append(address)
        return self.response


class PictureTestMixin:
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        for patcher in (override_settings(MEDIA_ROOT=media.name), patch.object(task_pictures, "time")):
            patcher.__enter__()
            self.addCleanup(patcher.__exit__, None, None, None)


class LocalizeTests(PictureTestMixin, SimpleTestCase):
    def test_picture_is_copied_once_and_the_link_replaced(self):
        session = FakeSession()
        markup = f'<p><img alt="x &gt; 0" class="tex" src="{REMOTE}"/></p>'

        first, failed = localize_pictures(markup, session)
        second, _ = localize_pictures(markup, session)

        self.assertEqual(failed, [])
        self.assertEqual(first, second)
        self.assertEqual(session.asked, [REMOTE])
        self.assertIn('alt="x &gt; 0" class="tex" src="/media/sdamgia/', first)
        name = media_name(first.split('src="')[1].split('"')[0])
        with default_storage.open(name) as f:
            self.assertEqual(f.read(), SVG)

    def test_other_sites_are_left_alone(self):
        session = FakeSession()
        markup = '<img src="https://example.com/a.png"><img src="https://sdamgia.ru.example.com/a.png">'

        self.assertEqual(localize_pictures(markup, session), (markup, []))
        self.assertEqual(session.asked, [])

    def test_failed_download_keeps_the_link(self):
        markup = f'<img src="{REMOTE}">'

        for session in (
            FakeSession(status=503),
            FakeSession(content_type="text/html"),
            FakeSession(content=b'<svg onload="alert(1)"/>'),
        ):
            with self.assertLogs("exam.services.task_pictures", "WARNING"):
                self.assertEqual(localize_pictures(markup, session), (markup, [REMOTE]))


class CommandTests(PictureTestMixin, TestCase):
    def test_old_tasks_get_local_pictures(self):
        task = CatalogTask.objects.create(exam_type=ExamType.OGE, text=f'<img src="{REMOTE}">')

        with patch.object(sdamgia.SdamgiaParser, "_session", return_value=FakeSession()):
            call_command("localize_images", stdout=io.StringIO())

        task.refresh_from_db()
        self.assertTrue(task.text.startswith('<img src="/media/sdamgia/'), task.text)


class ArchiveTests(PictureTestMixin, TestCase):
    def test_pictures_of_the_text_travel_with_the_variant(self):
        text, _ = localize_pictures(f'<img src="{REMOTE}">', FakeSession())
        variant = Variant.objects.create(number="1", exam_type=ExamType.OGE)
        Task.objects.create(variant=variant, number="1", text=text, correct_answer="1")
        archive = export_variants_to_zip(Variant.objects.all())

        name = media_name(text.split('"')[1])
        default_storage.delete(name)
        Variant.objects.all().delete()
        import_variants_from_zip(archive)

        self.assertEqual(Task.objects.get().text, text)
        self.assertTrue(default_storage.exists(name))


class SingleTaskImportTests(TestCase):
    def test_saved_task_with_a_lost_picture_is_not_shown_as_an_error(self):
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.client.login(username="teacher", password="pass")
        task = CatalogTask(exam_type=ExamType.OGE)
        note = "картинки не скачались"

        with patch.object(sdamgia, "import_task_to_catalog", return_value=(task, [note])):
            response = self.client.post(
                "/admin/catalog/import/",
                {"url": "https://math-oge.sdamgia.ru/problem?id=1", "import_type": "problem"},
                follow=True,
            )

        self.assertRedirects(response, "/admin/catalog/")
        self.assertContains(response, note)


class MarkupTests(SimpleTestCase):
    def parse(self, inner):
        page = f'<div class="prob_maindiv"><a href="/problem?id=1">1</a>{inner}</div>'
        with patch.object(sdamgia.SdamgiaParser, "_get", return_value=SimpleNamespace(text=page)):
            return sdamgia.SdamgiaParser()._parse_problem("1", "https://math-oge.sdamgia.ru", "13")

    def test_question_that_starts_like_a_solution_is_kept(self):
        task = self.parse(
            '<div class="pbody" id="body5">Решение какого из неравенств изображено?</div>'
            '<div class="pbody" id="sol1">Решение. Очевидно.</div>'
        )

        self.assertEqual(task["text"], "Решение какого из неравенств изображено?")

    def test_answer_block_wins_over_the_solution_text(self):
        task = self.parse(
            '<div class="pbody" id="sol1">Ответ: 348 мест.</div><div class="answer">Ответ: 1243,2|1250</div>'
        )

        self.assertEqual(task["correct_answer"], "1243,2|1250")


class EmptyTaskTests(TestCase):
    def test_variant_with_an_empty_task_is_hidden_and_reported(self):
        empty = {"number": "13", "text": "<br> ", "correct_answer": "4", "source_id": "1"}
        with (
            patch.object(sdamgia.SdamgiaParser, "_get_problem_ids_from_variant", return_value=[("13", "1")]),
            patch.object(sdamgia.SdamgiaParser, "_parse_problem", return_value=empty),
        ):
            variant, errors = sdamgia.import_variant_from_sdamgia("https://math-oge.sdamgia.ru/test?id=1")

        self.assertFalse(variant.is_active)
        self.assertTrue(any("№13" in error for error in errors), errors)
