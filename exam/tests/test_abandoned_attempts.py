"""An attempt the student walked away from is closed when its time is over."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from ..models import Attempt, ExamType, SchoolClass, Student, Task, Variant


class AbandonedAttemptTests(TestCase):
    def setUp(self):
        school_class = SchoolClass.objects.create(name="9Б", exam_type=ExamType.OGE)
        self.student = Student(full_name="Ушедший Ученик", school_class=school_class)
        self.student.set_password("pass")
        self.student.save()
        self.variant = Variant.objects.create(number="gone", exam_type=ExamType.OGE)
        Task.objects.create(variant=self.variant, number="1", correct_answer="5")
        self.client.post("/login/", {"full_name": "Ушедший Ученик", "password": "pass"})
        self.client.get(f"/exam/{self.variant.id}/")
        self.attempt = Attempt.objects.get()

        User.objects.create_user("admin_ab", password="pass", is_staff=True)
        self.admin = Client()
        self.admin.login(username="admin_ab", password="pass")

    def _started(self, ago):
        Attempt.objects.filter(id=self.attempt.id).update(started_at=timezone.now() - ago)

    def test_admin_page_closes_an_expired_attempt_at_the_deadline(self):
        self._started(timedelta(days=2))

        self.admin.get("/admin/dashboard/")

        self.attempt.refresh_from_db()
        self.assertTrue(self.attempt.is_finished)
        self.assertEqual(self.attempt.duration_seconds, self.variant.duration_minutes * 60)

    def test_running_attempt_is_left_alone(self):
        self._started(timedelta(minutes=10))

        self.admin.get("/admin/dashboard/")

        self.attempt.refresh_from_db()
        self.assertFalse(self.attempt.is_finished)

    def test_late_return_of_the_student_is_not_counted_in_the_duration(self):
        self._started(timedelta(days=2))

        self.client.get(f"/exam/{self.variant.id}/")

        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.duration_seconds, self.variant.duration_minutes * 60)
