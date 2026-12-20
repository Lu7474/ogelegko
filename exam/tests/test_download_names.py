"""Downloaded files must keep their Russian names.

A header with raw Cyrillic is encoded by Django as a whole, and the browser then
saves the file as "download.xlsx".
"""

import datetime
import io
import zipfile
from urllib.parse import quote

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import Attempt, ExamType, SchoolClass, Student, Task, Variant


class DownloadNameTests(TestCase):
    def setUp(self):
        User.objects.create_user("admin_dn", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="admin_dn", password="pass")
        school_class = SchoolClass.objects.create(name="9А", exam_type=ExamType.OGE)
        student = Student.objects.create(full_name="Иванов Иван", school_class=school_class)
        self.variant = Variant.objects.create(number="Контрольная 1/2", exam_type=ExamType.OGE)
        Task.objects.create(variant=self.variant, number="1", correct_answer="4")
        Attempt.objects.create(student=student, variant=self.variant, is_finished=True)
        self.today = datetime.date.today().strftime("%d-%m-%Y")

    def _assert_name(self, resp, name):
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Disposition"], f"attachment; filename*=utf-8''{quote(name)}")

    def test_excel_results(self):
        self._assert_name(self.client.get("/admin/export/"), f"Ведомость_{self.today}.xlsx")

    def test_word_results(self):
        self._assert_name(self.client.get("/admin/export/docx/"), f"Ведомость_{self.today}.docx")

    def test_printed_variant_with_answers_is_marked(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/print/teacher/")

        self._assert_name(resp, "Контрольная 1-2 вариант (с ответами).docx")

    def test_printed_variant_for_students_is_not_marked(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/print/student/")

        self._assert_name(resp, "Контрольная 1-2 вариант.docx")

    def test_zip_of_printed_variants(self):
        resp = self.client.post("/admin/variants/print-zip/", {"ids": [self.variant.id]})

        self._assert_name(resp, "Контрольная 1-2 (с ответами).zip")
        names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        self.assertEqual(names, ["Контрольная 1-2 вариант (с ответами).docx"])
