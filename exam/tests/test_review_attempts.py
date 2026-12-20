"""Attempts created by "repeat mistakes" are training: no grade, no effect on statistics."""

import io

from django.contrib.auth.models import User
from django.test import Client, TestCase
from docx import Document
from openpyxl import load_workbook

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant
from ..utils import compute_task_stats


class ReviewAttemptTests(TestCase):
    """The student misses tasks 16-18 and then solves all three in the repeat."""

    def setUp(self):
        self.school_class = SchoolClass.objects.create(name="9П", exam_type=ExamType.OGE)
        self.student = Student(full_name="Повторов Повтор", school_class=self.school_class)
        self.student.set_password("pass")
        self.student.save()
        self.variant = Variant.objects.create(number="real_v", exam_type=ExamType.OGE)
        for number in range(1, 20):
            Task.objects.create(variant=self.variant, number=str(number), correct_answer="5")

        self.client.post("/login/", {"full_name": "Повторов Повтор", "password": "pass"})
        self.first = self._solve(self.variant, wrong={"16", "17", "18"})
        self.client.post(f"/attempt/{self.first.id}/retry/")
        self.review_variant = Variant.objects.exclude(id=self.variant.id).get()
        self.review = self._solve(self.review_variant, wrong=set())

        User.objects.create_user("admin_rv", password="pass", is_staff=True)
        self.admin = Client()
        self.admin.login(username="admin_rv", password="pass")

    def _solve(self, variant, wrong):
        self.client.get(f"/exam/{variant.id}/")
        attempt = Attempt.objects.get(student=self.student, variant=variant, is_finished=False)
        for answer in attempt.answers.select_related("task"):
            answer.student_answer = "0" if answer.task.number in wrong else "5"
            answer.save()
        self.client.post(f"/exam/finish/{attempt.id}/")
        attempt.refresh_from_db()
        return attempt

    def test_repeat_keeps_original_task_numbers(self):
        numbers = [task.number for task in self.review_variant.tasks.order_by("id")]

        self.assertEqual(numbers, ["16", "17", "18"])

    def test_repeat_gets_no_grade(self):
        self.assertEqual(self.review.grade, "")
        self.assertEqual(self.first.grade, "4")

    def test_results_page_shows_training_instead_of_grade(self):
        resp = self.client.get(f"/results/{self.review.id}/")

        self.assertContains(resp, "Тренировка — без оценки")
        self.assertNotContains(resp, "Пока не получается")

    def test_grade_stored_before_the_change_is_not_shown(self):
        Attempt.objects.filter(id=self.review.id).update(grade="2")

        for url in ("/choose/", "/profile/"):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertContains(resp, "grade-badge-тренировка")
                self.assertNotContains(resp, "grade-badge-2")
        for url in (f"/results/{self.review.id}/", f"/attempt/{self.review.id}/"):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), "Оценка: 2")

    def test_task_statistics_ignore_repeat(self):
        stats = compute_task_stats(Answer.objects.all())

        self.assertEqual(stats["16"], {"tried": 1, "correct": 0})
        self.assertEqual(stats["1"], {"tried": 1, "correct": 1})

    def test_profile_counts_only_the_real_attempt(self):
        resp = self.client.get("/profile/")

        self.assertEqual(resp.context["avg_percentage"], 84)
        self.assertEqual(resp.context["graded_count"], 1)
        self.assertEqual(resp.context["chart_data"].count("percentage"), 1)
        self.assertEqual(len(resp.context["attempts"]), 2)

    def test_choose_page_counter_ignores_repeat(self):
        resp = self.client.get("/choose/")

        self.assertContains(resp, "Решено вариантов: 1")

    def test_dashboard_counts_only_real_attempts(self):
        resp = self.admin.get("/admin/dashboard/")

        self.assertEqual(resp.context["stats"]["attempts_count"], 1)
        self.assertEqual(resp.context["stats"]["variants_count"], 1)
        self.assertEqual(resp.context["class_stats"][0]["attempts_count"], 1)
        self.assertEqual(resp.context["class_stats"][0]["avg_percentage"], 84)
        self.assertEqual(len(resp.context["recent_attempts"]), 2)

    def test_class_statistics_count_only_real_attempts(self):
        resp = self.admin.get(f"/admin/classes/{self.school_class.id}/stats/")

        self.assertEqual(resp.context["total_attempts"], 1)
        self.assertEqual(resp.context["class_avg"], 84)
        self.assertEqual(resp.context["student_stats"][0]["last_attempt"].id, self.first.id)

    def test_student_pages_count_only_real_attempts(self):
        listing = self.admin.get("/admin/students/")
        page = self.admin.get(f"/admin/students/{self.student.id}/stats/")

        self.assertEqual(listing.context["students"][0].attempts_count, 1)
        self.assertEqual(page.context["avg_percentage"], 84)
        self.assertEqual(page.context["graded_count"], 1)
        self.assertEqual(len(page.context["attempts"]), 2)
        self.assertContains(page, "тренировка")

    def test_excel_export_skips_repeat(self):
        sheet = load_workbook(io.BytesIO(self.admin.get("/admin/export/").content)).active

        values = [str(cell.value) for row in sheet.iter_rows() for cell in row]
        self.assertIn("real_v", values)
        self.assertNotIn(self.review_variant.number, values)

    def test_docx_export_skips_repeat(self):
        table = Document(io.BytesIO(self.admin.get("/admin/export/docx/").content)).tables[-1]

        cells = [cell.text for row in table.rows for cell in row.cells]
        self.assertIn("real_v", cells)
        self.assertNotIn(self.review_variant.number, cells)

    def test_notification_marks_repeat_without_grade(self):
        data = self.admin.get("/admin/api/new-attempts/", {"since": "2020-01-01T00:00:00Z"}).json()

        grades = {item["variant"]: item["grade"] for item in data["attempts"]}
        self.assertEqual(grades, {"real_v": "4", self.review_variant.number: ""})
