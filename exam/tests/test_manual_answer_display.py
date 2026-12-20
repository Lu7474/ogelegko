"""Part 2 tasks have no reference answer: show the score instead of an empty line."""

from django.test import TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant


class ManualAnswerDisplayTests(TestCase):
    def setUp(self):
        school_class = SchoolClass.objects.create(name="9Р", exam_type=ExamType.OGE)
        student = Student(full_name="Разборов Роман", school_class=school_class)
        student.set_password("pass")
        student.save()
        variant = Variant.objects.create(number="man", exam_type=ExamType.OGE)
        task = Task.objects.create(
            variant=variant, number="20", correct_answer="", points=2, manual_grading=True
        )
        self.attempt = Attempt.objects.create(student=student, variant=variant, is_finished=True)
        self.answer = Answer.objects.create(
            attempt=self.attempt, task=task, student_answer="решение", is_correct=None
        )
        self.client.post("/login/", {"full_name": "Разборов Роман", "password": "pass"})
        self.urls = (f"/results/{self.attempt.id}/", f"/attempt/{self.attempt.id}/")

    def test_no_empty_reference_answer_line(self):
        for is_correct, points in ((None, None), (False, 0)):
            Answer.objects.filter(id=self.answer.id).update(is_correct=is_correct, awarded_points=points)
            for url in self.urls:
                with self.subTest(url=url, points=points):
                    self.assertNotContains(self.client.get(url), "Правильный:")

    def test_score_is_shown_after_grading(self):
        Answer.objects.filter(id=self.answer.id).update(is_correct=False, awarded_points=0)

        for url in self.urls:
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), "Балл: <strong>0 из 2</strong>")
