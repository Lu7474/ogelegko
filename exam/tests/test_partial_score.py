"""A task graded with part of its points is neither "correct" nor "wrong"."""

from django.test import TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant


class PartialScoreTests(TestCase):
    def setUp(self):
        school_class = SchoolClass.objects.create(name="9Ч", exam_type=ExamType.OGE)
        student = Student(full_name="Частичный Балл", school_class=school_class)
        student.set_password("pass")
        student.save()
        variant = Variant.objects.create(number="part", exam_type=ExamType.OGE)
        self.attempt = Attempt.objects.create(
            student=student, variant=variant, is_finished=True, score=4, max_score=5
        )
        # number, points, awarded, is_correct
        for number, points, awarded, is_correct in (
            ("1", 1, None, True),  # automatic
            ("20", 2, 2, True),  # graded in full
            ("21", 2, 1, True),  # graded partly
        ):
            task = Task.objects.create(
                variant=variant,
                number=number,
                correct_answer="",
                points=points,
                manual_grading=awarded is not None,
            )
            Answer.objects.create(
                attempt=self.attempt, task=task, awarded_points=awarded, is_correct=is_correct
            )
        self.client.post("/login/", {"full_name": "Частичный Балл", "password": "pass"})

    def test_partial_answer_is_not_counted_as_correct(self):
        self.assertEqual(self.attempt.correct_count, 2)
        self.assertEqual([a.is_partial for a in self.attempt.answers.order_by("id")], [False, False, True])

    def test_results_page_shows_partial(self):
        resp = self.client.get(f"/results/{self.attempt.id}/")

        self.assertContains(resp, "Частично: 1 из 2", count=1)
        self.assertContains(resp, "dot-partial", count=1)

    def test_attempt_view_shows_partial(self):
        resp = self.client.get(f"/attempt/{self.attempt.id}/")

        self.assertContains(resp, "Частично: 1 из 2", count=1)
        self.assertContains(resp, "task-partial", count=1)
        self.assertContains(resp, "task-correct", count=2)
