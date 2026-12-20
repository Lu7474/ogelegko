"""Students of an archived class cannot use the site; their results stay."""

from django.core.cache import cache
from django.test import TestCase

from ..models import ExamType, SchoolClass, Student


class ArchivedClassTests(TestCase):
    CREDENTIALS = {"full_name": "Выпускник Прошлый", "password": "pass"}

    def setUp(self):
        cache.clear()
        self.school_class = SchoolClass.objects.create(name="9А-архив", exam_type=ExamType.OGE)
        student = Student(full_name="Выпускник Прошлый", school_class=self.school_class)
        student.set_password("pass")
        student.save()

    def _archive(self, archived=True):
        SchoolClass.objects.filter(id=self.school_class.id).update(is_active=not archived)

    def test_login_is_refused_with_a_reason(self):
        self._archive()

        resp = self.client.post("/login/", self.CREDENTIALS)

        self.assertContains(resp, "Класс в архиве")
        self.assertNotIn("student_id", self.client.session)

    def test_logged_in_student_loses_access(self):
        self.client.post("/login/", self.CREDENTIALS)
        self._archive()

        self.assertRedirects(self.client.get("/choose/"), "/login/", fetch_redirect_response=False)

    def test_restored_class_works_again(self):
        self._archive()
        self._archive(False)

        self.client.post("/login/", self.CREDENTIALS)

        self.assertEqual(self.client.get("/choose/").status_code, 200)

    def test_refusal_does_not_count_as_a_wrong_password(self):
        self._archive()
        for _ in range(7):
            resp = self.client.post("/login/", self.CREDENTIALS)

        self.assertContains(resp, "Класс в архиве")
