"""Parsing and importing of the ФИПИ bank.

The pages below are small hand-written copies of the markup the parser looks for.
They check our logic, not that the site still has this markup.
"""

import json
import tempfile
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from ..models import CatalogImportSession, CatalogTask, ExamType, TaskSource
from ..parsers import fipi
from ..parsers.sdamgia import ParserError
from ..views.admin_catalog import _run_fipi_import_job

PROJ = "A" * 32


def qblock(number, guid, content):
    return (
        f'<div class="qblock" id="q{number}">'
        f'<input type="hidden" name="guid" value="{guid}">'
        f'<table><tr><td class="cell_0">{content}</td></tr></table></div>'
        f'<div id="i{number}"><table><tr><td>Тема:</td><td>Алгебра</td></tr></table></div>'
    )


def mathml(body):
    soup = BeautifulSoup(f"<m:math>{body}</m:math>", "html.parser")
    return fipi._mathml_to_html(soup.find("m:math"))


class AddressAndCountTests(SimpleTestCase):
    def test_project_id_from_the_address(self):
        self.assertEqual(fipi._extract_proj_guid(f"https://oge.fipi.ru/bank/?proj={'a' * 32}"), PROJ)
        self.assertIsNone(fipi._extract_proj_guid("https://fipi.ru/"))

    def test_number_of_tasks(self):
        self.assertEqual(fipi._count("<script>setQCount(45, 1)</script>"), 45)
        self.assertEqual(fipi._count("Всего: 12"), 12)
        self.assertEqual(fipi._count("пусто"), 0)


class FormulaTests(SimpleTestCase):
    def test_power_and_index(self):
        self.assertEqual(mathml("<m:msup><m:mi>x</m:mi><m:mn>2</m:mn></m:msup>"), "x<sup>2</sup>")
        self.assertEqual(mathml("<m:msub><m:mi>a</m:mi><m:mn>1</m:mn></m:msub>"), "a<sub>1</sub>")

    def test_fraction_and_root(self):
        self.assertEqual(
            mathml("<m:mfrac><m:mn>1</m:mn><m:mn>2</m:mn></m:mfrac>"),
            '<span class="math-frac"><span>1</span><span>2</span></span>',
        )
        self.assertEqual(mathml("<m:msqrt><m:mn>5</m:mn></m:msqrt>"), "√(5)")

    def test_cell_text(self):
        cell = 'дубль <p>Решите <m:math><m:mo>\u2212</m:mo><m:mn>3</m:mn></m:math> <img src="/a.png"></p>'

        result = fipi._process_cell_html(cell)

        self.assertEqual(result, f'<p>Решите -3 <img src="{fipi.FIPI_BASE}/a.png"></p>')


class PageTests(SimpleTestCase):
    def test_task_with_text_theme_and_pictures(self):
        content = (
            "<p>Найдите <img src=\"/docs/inline.png\"></p><script>ShowPictureQ('docs/popup.png')</script>"
        )

        with patch.object(fipi, "_get", return_value=qblock(1, "g1", content)):
            [task] = fipi._parse_page(MagicMock(), PROJ, 0)

        self.assertEqual(task["guid"], "g1")
        self.assertEqual(task["theme"], "Алгебра")
        self.assertNotIn("<script", task["html"])
        self.assertEqual(task["inline_image_urls"], [f"{fipi.FIPI_BASE}/docs/inline.png"])
        self.assertEqual(task["popup_image_urls"], [f"{fipi.FIPI_BASE}/docs/popup.png"])

    def test_block_without_an_id_is_skipped(self):
        with patch.object(fipi, "_get", return_value='<div class="qblock" id="q1">x</div>'):
            self.assertEqual(fipi._parse_page(MagicMock(), PROJ, 0), [])

    def test_preview_lists_the_topics(self):
        index = (
            "<input type='checkbox' name='theme' value='1'> Раздел"
            "<input type='checkbox' name='theme' value='1.1'> Числа (7)"
        )

        with patch.object(fipi, "_get", side_effect=["setQCount(150)", index]):
            preview = fipi.fipi_get_preview(f"https://oge.fipi.ru/bank/?proj={PROJ}")

        self.assertEqual((preview["total"], preview["pages"]), (150, 2))
        self.assertEqual(preview["topics"], [{"code": "1.1", "name": "Числа", "count": 7}])

    def test_address_without_a_project(self):
        with patch.object(fipi.requests, "get", side_effect=OSError):
            with self.assertRaises(ParserError):
                fipi.fipi_get_preview("https://fipi.ru/")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ImportTests(TestCase):
    def setUp(self):
        self.session = CatalogImportSession.objects.create(source=TaskSource.FIPI)

    def task(self, guid, text):
        return {
            "guid": guid,
            "html": text,
            "inline_image_urls": [],
            "popup_image_urls": [],
            "image_urls": [],
            "theme": "",
        }

    def run_import(self, *tasks):
        with (
            patch.object(fipi, "_get", return_value=f"setQCount({len(tasks)})"),
            patch.object(fipi, "_parse_page", return_value=list(tasks)),
        ):
            fipi.import_fipi_to_catalog(PROJ, ExamType.OGE, "", self.session.id)
        self.session.refresh_from_db()

    def test_new_tasks_wait_for_the_teacher(self):
        self.run_import(self.task("g1", "Первое"), self.task("g2", "Второе"))

        self.assertEqual(self.session.tasks_added, 2)
        task = CatalogTask.objects.get(fipi_guid="g1")
        self.assertEqual((task.manual_grading, task.points, task.task_number), (True, 2, None))

    def test_repeats_by_id_and_by_text(self):
        CatalogTask.objects.create(
            exam_type=ExamType.OGE, text="Уже есть", text_hash=CatalogTask.compute_hash("Уже есть")
        )
        CatalogTask.objects.create(exam_type=ExamType.OGE, text="x", fipi_guid="g1")

        self.run_import(self.task("g1", "Новое"), self.task("g2", "уже   есть"))

        self.assertEqual(
            (self.session.tasks_added, self.session.tasks_skipped, self.session.tasks_duplicate), (0, 1, 1)
        )
        self.assertEqual(json.loads(self.session.notes)[0]["guid"], "g2")

    def test_unreachable_site(self):
        with patch.object(fipi, "_get", side_effect=ParserError("нет связи")):
            with self.assertRaises(ParserError):
                fipi.import_fipi_to_catalog(PROJ, ExamType.OGE, "", self.session.id)

        self.session.refresh_from_db()
        self.assertEqual((self.session.status, self.session.notes), ("error", "нет связи"))


class SeveralThemesTests(TestCase):
    """The history entry must not say "done" while other themes are still being imported."""

    def test_done_only_after_the_last_theme(self):
        session = CatalogImportSession.objects.create(source=TaskSource.FIPI)
        seen = []

        def page(*args):
            seen.append(CatalogImportSession.objects.get(id=session.id).status)
            return []

        with (
            patch.object(fipi, "_post", return_value="setQCount(1)"),
            patch.object(fipi, "_parse_page", side_effect=page),
            patch.object(connection, "close"),  # the job closes the connection of its own thread
        ):
            _run_fipi_import_job("job", PROJ, ExamType.OGE, "1.1,1.2", session.id)

        session.refresh_from_db()
        self.assertEqual((seen, session.status), (["running", "running"], "done"))
