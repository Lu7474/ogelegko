"""A longer list must not cost more queries."""

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, TaskImage, Variant


class QueryCountTests(TestCase):
    def setUp(self):
        self.school_class = SchoolClass.objects.create(name="9А", exam_type=ExamType.OGE)
        self.student = Student(full_name="Иванов Иван", school_class=self.school_class)
        self.student.set_password("pass")
        self.student.save()
        self.variant = Variant.objects.create(number="v", exam_type=ExamType.OGE, max_attempts=0)
        self.tasks = [self.add_task(number) for number in range(1, 4)]
        self.add_attempt()
        self.pupil = Client()
        self.pupil.post("/", {"full_name": "Иванов Иван", "password": "pass"})
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.teacher = Client()
        self.teacher.login(username="teacher", password="pass")

    def add_task(self, number):
        task = Task.objects.create(variant=self.variant, number=str(number), correct_answer="1")
        TaskImage.objects.create(task=task, image="tasks/x.png")
        return task

    def add_attempt(self):
        attempt = Attempt.objects.create(
            student=self.student,
            variant=self.variant,
            is_finished=True,
            finished_at=timezone.now(),
            max_score=3,
        )
        for task in self.tasks:
            Answer.objects.create(attempt=attempt, task=task, is_correct=True)
        return attempt

    def queries(self, client, url):
        with CaptureQueriesContext(connection) as context:
            response = client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return len(context)

    def assert_lists_cost_the_same(self, client, urls):
        before = {url: self.queries(client, url) for url in urls}
        for _ in range(8):
            self.add_attempt()
        self.assertEqual({url: self.queries(client, url) for url in urls}, before)

    def test_pupil_pages(self):
        first = Attempt.objects.get()
        self.assert_lists_cost_the_same(self.pupil, ["/choose/", "/profile/", f"/results/{first.id}/"])

    def test_teacher_pages(self):
        self.assert_lists_cost_the_same(
            self.teacher,
            [
                "/admin/dashboard/",
                f"/admin/students/{self.student.id}/stats/",
                f"/admin/variants/{self.variant.id}/stats/",
                "/admin/export/docx/",
            ],
        )

    def test_exam_page_does_not_query_every_task(self):
        def start_queries():
            return self.queries(
                self.pupil, f"/exam/{Attempt.objects.filter(is_finished=False).get().variant_id}/"
            )

        variant = self.variant
        self.pupil.get(f"/exam/{variant.id}/")
        before = start_queries()
        for number in range(4, 12):
            self.add_task(number)
        self.pupil.get(f"/exam/{variant.id}/")  # creates the answers for the new tasks
        self.assertEqual(start_queries(), before)

    def test_counters_of_a_list_equal_the_ones_of_a_single_attempt(self):
        attempt = Attempt.objects.get()
        partial, pending, _solved = attempt.answers.order_by("task_id")
        Task.objects.filter(id=partial.task_id).update(points=2)
        partial.awarded_points = 1
        partial.save()
        pending.is_correct = None
        pending.save()

        listed = Attempt.objects.with_counts().get(id=attempt.id)

        for name in ("correct_count", "total_count", "pending_answers_count"):
            self.assertEqual(getattr(listed, name), getattr(attempt, name), name)
        self.assertEqual((listed.correct_count, listed.total_count, listed.pending_answers_count), (1, 3, 1))
