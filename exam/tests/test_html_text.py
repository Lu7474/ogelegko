import tempfile
from pathlib import Path

import fitz
from bs4 import BeautifulSoup
from django.test import SimpleTestCase, TestCase, override_settings

from ..models import CatalogImportSession, ExamType, Task, TaskSource
from ..parsers.pdf import _process_pdf_print_solve
from ..parsers.sdamgia import sanitize_html


def _visible_text(condition):
    """What is left to read once the condition is put into a page."""
    page = f"<div>{sanitize_html(condition)}</div>"
    return BeautifulSoup(page, "html.parser").get_text()


class LessThanSignTests(SimpleTestCase):
    def test_inequalities_stay_readable(self):
        for condition in (
            "Решите 0<x<5 и найдите x",
            "При a<b найдите c",
            "Верно ли, что x<a, y>b?",
            "Найдите x<y и y>0",
            "Сравните </x и 1",
        ):
            with self.subTest(condition=condition):
                self.assertEqual(_visible_text(condition), condition)

    def test_spaced_inequality_is_stored_as_typed(self):
        self.assertEqual(sanitize_html("0 < x < 5, x<3"), "0 < x < 5, x<3")

    def test_real_markup_is_not_touched(self):
        markup = (
            '<p class="a">Текст<br/><br /></p><!-- note -->'
            '<img src="f.svg" alt="x &lt; 1" style="vertical-align:-3px">'
            '<table border="1" cellpadding=4><tr><td>1</td></tr></table>'
            '<m:math xmlns:m="http://www.w3.org/1998/Math/MathML"><m:mi>x</m:mi></m:math>'
        )
        self.assertEqual(sanitize_html(markup), markup)

    def test_second_pass_changes_nothing(self):
        once = sanitize_html("При a<b найдите c")

        self.assertEqual(sanitize_html(once), once)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class PdfImportLessThanSignTests(TestCase):
    def test_inequality_from_pdf_is_escaped(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pdf_path = Path(folder.name) / "sample.pdf"
        document = fitz.open()
        page = document.new_page()
        for row, line in enumerate(["Given a<b", "1. Solve 0<x<5"]):
            page.insert_text((40, 40 + row * 22), line)
        document.save(str(pdf_path))
        document.close()
        session = CatalogImportSession.objects.create(source=TaskSource.PRINT_SOLVE, url="sample.pdf")

        _process_pdf_print_solve(pdf_path, ExamType.OGE, False, True, session)

        task = Task.objects.get()
        self.assertEqual(task.text, "Solve 0&lt;x<5")
        self.assertEqual(task.shared_context, "Given a&lt;b")
