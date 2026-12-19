from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant
from ..utils import compute_task_stats


class PendingAnswersInStatisticsTests(TestCase):
    """Task 20 is answered three times: graded once (correct), twice still waiting for the teacher."""

    def setUp(self):
        school_class = SchoolClass.objects.create(name="9С", exam_type=ExamType.OGE)
        self.student = Student.objects.create(full_name="Ожидающий Проверки", school_class=school_class)
        self.variant = Variant.objects.create(number="pending_v", exam_type=ExamType.OGE)
        self.task = Task.objects.create(
            variant=self.variant, number="20", correct_answer="", points=2, manual_grading=True
        )
        for is_correct in (True, None, None):
            attempt = Attempt.objects.create(
                student=self.student, variant=self.variant, is_finished=True, max_score=2
            )
            Answer.objects.create(
                attempt=attempt, task=self.task, student_answer="решение", is_correct=is_correct
            )

        User.objects.create_user("admin_ps", password="pass", is_staff=True)
        self.admin = Client()
        self.admin.login(username="admin_ps", password="pass")

    def test_task_stats_skip_pending_answers(self):
        self.assertEqual(compute_task_stats(Answer.objects.all()), {"20": {"tried": 1, "correct": 1}})

    def test_only_pending_answers_give_no_statistics(self):
        Answer.objects.filter(is_correct=True).update(is_correct=None)

        self.assertEqual(compute_task_stats(Answer.objects.all()), {})

    def test_pending_task_is_not_in_tasks_to_repeat(self):
        resp = self.admin.get(f"/admin/students/{self.student.id}/stats/")

        self.assertEqual(resp.context["task_perf_list"][0]["percentage"], 100)
        self.assertEqual(resp.context["weak_tasks"], [])

    def test_variant_stats_skip_pending_answers(self):
        resp = self.admin.get(f"/admin/variants/{self.variant.id}/stats/")

        stats = resp.context["task_stats"][0]
        self.assertEqual((stats["correct"], stats["total"], stats["percentage"]), (1, 1, 100))

    def test_variant_stats_do_not_flag_task_with_only_pending_answers(self):
        Answer.objects.filter(is_correct=True).update(is_correct=None)

        resp = self.admin.get(f"/admin/variants/{self.variant.id}/stats/")

        self.assertNotContains(resp, 'class="row-weak"')
        self.assertNotContains(resp, "perf-badge-low")
