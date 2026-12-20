"""Admin lists must ask the database for an order: without it the rows come as it pleases."""

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from ..models import ExamType, SchoolClass, Student, Variant


class AdminListOrderTests(TestCase):
    def setUp(self):
        User.objects.create_user("admin_or", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="admin_or", password="pass")
        # created out of order on purpose
        second = SchoolClass.objects.create(name="9Б", exam_type=ExamType.OGE)
        first = SchoolClass.objects.create(name="9А", exam_type=ExamType.OGE)
        for name, school_class in (
            ("Яшин", second),
            ("Белов", second),
            ("Антонов", first),
            ("Волков", first),
        ):
            Student.objects.create(full_name=name, school_class=school_class)
        for number in ("old", "middle", "new"):
            Variant.objects.create(number=number, exam_type=ExamType.OGE)

    def test_students_go_by_class_then_name(self):
        students = self.client.get("/admin/students/").context["students"]

        self.assertEqual([s.full_name for s in students], ["Антонов", "Волков", "Белов", "Яшин"])

    def test_classes_go_by_name(self):
        classes = self.client.get("/admin/classes/").context["classes"]

        self.assertTrue(classes.ordered)
        self.assertEqual([c.name for c in classes], ["9А", "9Б"])

    def test_dashboard_classes_go_by_name(self):
        with CaptureQueriesContext(connection) as captured:
            resp = self.client.get("/admin/dashboard/")

        query = next(q["sql"] for q in captured if "student_count" in q["sql"])
        self.assertIn("ORDER BY", query)
        self.assertEqual([row["school_class"].name for row in resp.context["class_stats"]], ["9А", "9Б"])

    def test_variants_go_newest_first(self):
        variants = self.client.get("/admin/variants/").context["variants"]

        self.assertTrue(variants.paginator.object_list.ordered)
        self.assertEqual([v.number for v in variants], ["new", "middle", "old"])
