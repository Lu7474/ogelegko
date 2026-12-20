"""Statistics are counted in one query, however many classes and answers there are."""

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant
from ..utils import compute_task_stats


class StatisticsQueryTests(TestCase):
    def setUp(self):
        self.variant = Variant.objects.create(number="v", exam_type=ExamType.OGE)
        self.task = Task.objects.create(variant=self.variant, number="1", correct_answer="1")
        self.add_class("9А")
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.teacher = Client()
        self.teacher.login(username="teacher", password="pass")

    def add_class(self, name):
        school_class = SchoolClass.objects.create(name=name, exam_type=ExamType.OGE)
        student = Student.objects.create(full_name=name, school_class=school_class, password_hash="x")
        attempt = Attempt.objects.create(
            student=student,
            variant=self.variant,
            is_finished=True,
            finished_at=timezone.now(),
            score=1,
            max_score=2,
        )
        Answer.objects.create(attempt=attempt, task=self.task, is_correct=True)

    def dashboard_queries(self):
        with CaptureQueriesContext(connection) as context:
            self.teacher.get("/admin/dashboard/")
        return len(context)

    def test_dashboard_does_not_query_every_class(self):
        before = self.dashboard_queries()
        for name in ("9Б", "9В", "9Г"):
            self.add_class(name)
        self.assertEqual(self.dashboard_queries(), before)

    def test_task_stats_take_one_query(self):
        self.add_class("9Б")
        with self.assertNumQueries(1):
            stats = compute_task_stats(Answer.objects.all())
        self.assertEqual(stats, {"1": {"tried": 2, "correct": 2}})
