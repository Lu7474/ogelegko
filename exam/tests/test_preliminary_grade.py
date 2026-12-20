"""While the teacher has not graded part 2, the student's grade is shown as preliminary."""

from django.test import TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant


class PreliminaryGradeTests(TestCase):
    def setUp(self):
        school_class = SchoolClass.objects.create(name="9П", exam_type=ExamType.OGE)
        student = Student(full_name="Оценкин Коля", school_class=school_class)
        student.set_password("pass")
        student.save()
        variant = Variant.objects.create(number="prelim", exam_type=ExamType.OGE)
        Task.objects.create(variant=variant, number="1", correct_answer="5")
        Task.objects.create(variant=variant, number="20", correct_answer="", points=2, manual_grading=True)
        self.client.post("/login/", {"full_name": "Оценкин Коля", "password": "pass"})
        self.client.get(f"/exam/{variant.id}/")
        self.attempt = Attempt.objects.get()
        self.client.post(f"/exam/finish/{self.attempt.id}/")

    def _grade_the_manual_task(self):
        Answer.objects.filter(task__number="20").update(is_correct=True, awarded_points=2)

    def test_results_page_says_the_grade_is_preliminary(self):
        resp = self.client.get(f"/results/{self.attempt.id}/")

        self.assertContains(resp, "Предварительная оценка · на проверке заданий: 1")
        self.assertContains(resp, "может стать выше")
        self.assertNotContains(resp, "Пока не получается")
        self.assertNotContains(resp, "grade-2")

    def test_lists_and_attempt_view_say_the_same(self):
        for url in ("/choose/", "/profile/"):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertContains(resp, "предв. 2")
                self.assertNotContains(resp, "grade-badge-2")
        resp = self.client.get(f"/attempt/{self.attempt.id}/")
        self.assertContains(resp, "Предварительная оценка: 2")

    def test_graded_attempt_is_shown_as_usual(self):
        self._grade_the_manual_task()

        resp = self.client.get(f"/results/{self.attempt.id}/")

        self.assertNotContains(resp, "Предварительн")
        self.assertContains(resp, "grade-2")
        self.assertContains(self.client.get("/choose/"), "grade-badge-2")
