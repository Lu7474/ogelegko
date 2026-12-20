"""Russian word forms after a number: 1 ответ, 2 ответа, 5 ответов."""

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant
from ..templatetags.exam_tags import ru_plural


class RussianPluralTests(TestCase):
    def test_forms(self):
        forms = "ответ,ответа,ответов"
        for number, word in (
            (0, "ответов"),
            (1, "ответ"),
            (2, "ответа"),
            (5, "ответов"),
            (11, "ответов"),
            (14, "ответов"),
            (21, "ответ"),
            (22, "ответа"),
            (111, "ответов"),
        ):
            with self.subTest(number=number):
                self.assertEqual(ru_plural(number, forms), word)

    def test_admin_pages_use_full_words(self):
        User.objects.create_user("admin_pl", password="pass", is_staff=True)
        admin = Client()
        admin.login(username="admin_pl", password="pass")
        school_class = SchoolClass.objects.create(name="9Л", exam_type=ExamType.OGE)
        student = Student.objects.create(full_name="Счётный Ученик", school_class=school_class)
        variant = Variant.objects.create(number="pl", exam_type=ExamType.OGE)
        task = Task.objects.create(variant=variant, number="20", correct_answer="", manual_grading=True)
        attempts = [
            Attempt.objects.create(student=student, variant=variant, is_finished=True) for _ in range(5)
        ]
        for attempt in attempts:
            Answer.objects.create(attempt=attempt, task=task, is_correct=None)

        dashboard = admin.get("/admin/dashboard/")
        bulk = admin.get(f"/admin/classes/{school_class.id}/bulk-grade/", {"ids": [a.id for a in attempts]})

        self.assertContains(dashboard, "5 попыток")
        self.assertContains(bulk, "</strong> ответов")
