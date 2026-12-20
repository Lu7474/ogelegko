"""Deleting a variant also deletes the "repeat mistakes" variants made from it."""

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import Attempt, ExamType, SchoolClass, Student, Variant


class ReviewCleanupTests(TestCase):
    def setUp(self):
        User.objects.create_user("admin_rc", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="admin_rc", password="pass")
        school_class = SchoolClass.objects.create(name="9Х", exam_type=ExamType.OGE)
        self.student = Student.objects.create(full_name="Повторяющий Петя", school_class=school_class)

        self.original = self._variant("12")
        first = self._attempt(self.original)
        # the names are built the same way retry_mistakes builds them
        self.review = self._variant(f"ошибки_12_{first.id}")
        second = self._attempt(self.review)
        self.review_of_review = self._variant(f"ошибки_{self.review.number}_{second.id}")
        self.other = self._variant("13")
        self.other_review = self._variant(f"ошибки_13_{self._attempt(self.other).id}")

    def _variant(self, number):
        return Variant.objects.create(number=number, exam_type=ExamType.OGE)

    def _attempt(self, variant):
        return Attempt.objects.create(student=self.student, variant=variant, is_finished=True)

    def _left(self):
        return set(Variant.objects.values_list("number", flat=True))

    def test_delete_removes_the_variant_with_its_repeats(self):
        self.client.post(f"/admin/variants/{self.original.id}/delete/")

        self.assertEqual(self._left(), {"13", self.other_review.number})

    def test_bulk_delete_does_the_same(self):
        self.client.post("/admin/variants/bulk-delete/", {"ids": [self.original.id, self.other.id]})

        self.assertEqual(self._left(), set())
