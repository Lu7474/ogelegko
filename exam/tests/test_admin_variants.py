import io

from django.contrib.auth.models import User
from django.test import Client, TestCase
from docx import Document

from ..models import (
    Answer,
    Attempt,
    ExamType,
    SchoolClass,
    Student,
    Task,
    TaskImage,
    TaskSource,
    Variant,
)


def _admin_client(username="adm_var"):
    client = Client()
    User.objects.create_user(username, password="pass", is_staff=True)
    client.login(username=username, password="pass")
    return client


def _make_variant(number="v1", exam_type=ExamType.OGE, is_active=True):
    return Variant.objects.create(number=number, exam_type=exam_type, is_active=is_active)


class VariantAddTests(TestCase):
    def setUp(self):
        self.client = _admin_client()

    def test_add_variant_creates_and_redirects(self):
        resp = self.client.post(
            "/admin/variants/add/",
            {
                "number": "new_v1",
                "exam_type": ExamType.OGE,
                "max_attempts": "3",
                "task_1_answer": "42",
                "task_1_text": "Вопрос",
                "task_1_source": TaskSource.MANUAL,
                "task_1_points": "1",
            },
        )
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertTrue(Variant.objects.filter(number="new_v1").exists())

    def test_add_variant_empty_number_shows_error(self):
        resp = self.client.post(
            "/admin/variants/add/",
            {"number": "", "exam_type": ExamType.OGE, "max_attempts": "3"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Введите номер")

    def test_add_variant_duplicate_shows_error(self):
        _make_variant("dup_v")
        resp = self.client.post(
            "/admin/variants/add/",
            {"number": "dup_v", "exam_type": ExamType.OGE, "max_attempts": "3"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "уже существует")

    def test_get_add_returns_200(self):
        resp = self.client.get("/admin/variants/add/")
        self.assertEqual(resp.status_code, 200)


class VariantEditTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var2")
        self.variant = _make_variant("edit_v1")
        Task.objects.create(variant=self.variant, number="1", text="q", correct_answer="a", points=1)

    def test_edit_variant_updates_number(self):
        resp = self.client.post(
            f"/admin/variants/{self.variant.id}/edit/",
            {
                "number": "edit_v1_renamed",
                "exam_type": ExamType.OGE,
                "max_attempts": "2",
                "task_1_answer": "a",
                "task_1_text": "q",
                "task_1_source": TaskSource.MANUAL,
                "task_1_points": "1",
            },
        )
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.number, "edit_v1_renamed")

    def test_edit_variant_empty_number_shows_error(self):
        resp = self.client.post(
            f"/admin/variants/{self.variant.id}/edit/",
            {"number": "", "exam_type": ExamType.OGE, "max_attempts": "2"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Введите номер")

    def test_get_edit_returns_200(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/edit/")
        self.assertEqual(resp.status_code, 200)


class VariantEditTasksTests(TestCase):
    """Editing must keep images and student answers attached to their own tasks."""

    def setUp(self):
        self.client = _admin_client(username="adm_var_tasks")
        self.variant = _make_variant("tasks_v1")

    def _add_tasks(self, *numbers):
        return {
            n: Task.objects.create(
                variant=self.variant, number=n, text=f"T{n}", correct_answer=n, image=f"tasks/{n}.png"
            )
            for n in numbers
        }

    def _finish_attempt(self, tasks):
        cls = SchoolClass.objects.create(name="9Т", exam_type=ExamType.OGE)
        student = Student.objects.create(full_name="Тестов Тест", school_class=cls, password_hash="x")
        attempt = Attempt.objects.create(student=student, variant=self.variant, is_finished=True)
        for number, task in tasks.items():
            Answer.objects.create(attempt=attempt, task=task, student_answer=number, is_correct=True)

    def _post(self, *numbers, variant_number="tasks_v1", prefix="T"):
        data = {"number": variant_number, "exam_type": ExamType.OGE, "max_attempts": "3"}
        for n in numbers:
            data[f"task_{n}_text"] = f"{prefix}{n}"
            data[f"task_{n}_answer"] = n
            data[f"task_{n}_source"] = TaskSource.MANUAL
            data[f"task_{n}_points"] = "1"
        return self.client.post(f"/admin/variants/{self.variant.id}/edit/", data)

    def _state(self):
        return list(self.variant.tasks.order_by("id").values_list("id", "number", "text", "image"))

    def test_remove_middle_task_keeps_others_intact(self):
        self._add_tasks("1", "2", "3", "4")
        expected = [row for row in self._state() if row[1] != "2"]
        resp = self._post("1", "3", "4")
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertEqual(self._state(), expected)

    def test_rejected_removal_changes_nothing(self):
        self._finish_attempt(self._add_tasks("1", "2", "3"))
        before = self._state()
        resp = self._post("1", "3", "4", variant_number="renamed", prefix="changed")
        self.assertContains(resp, "Нельзя удалить задания")
        self.assertEqual(self._state(), before)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.number, "tasks_v1")

    def test_fractional_numbers_survive_and_update(self):
        tasks = self._add_tasks("1", "19.1", "19.2")
        resp = self._post("1", "19.1", "19.2", prefix="new")
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertEqual(self._state(), [(t.id, n, f"new{n}", f"tasks/{n}.png") for n, t in tasks.items()])

    def test_edit_page_does_not_renumber_saved_tasks(self):
        self._add_tasks("1", "19.1")
        edit_page = self.client.get(f"/admin/variants/{self.variant.id}/edit/")
        self.assertContains(edit_page, 'name="task_19.1_answer"')
        self.assertNotContains(edit_page, "block.dataset.index = num")
        self.assertContains(self.client.get("/admin/variants/add/"), "block.dataset.index = num")


class VariantDeleteTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var3")
        self.variant = _make_variant("del_v1")

    def test_delete_removes_variant(self):
        resp = self.client.post(f"/admin/variants/{self.variant.id}/delete/")
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertFalse(Variant.objects.filter(id=self.variant.id).exists())

    def test_delete_get_not_allowed(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/delete/")
        self.assertEqual(resp.status_code, 405)


class VariantToggleTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var4")
        self.variant = _make_variant("tog_v1", is_active=True)

    def test_toggle_deactivates(self):
        self.client.post(f"/admin/variants/{self.variant.id}/toggle/")
        self.variant.refresh_from_db()
        self.assertFalse(self.variant.is_active)

    def test_toggle_activates(self):
        self.variant.is_active = False
        self.variant.save()
        self.client.post(f"/admin/variants/{self.variant.id}/toggle/")
        self.variant.refresh_from_db()
        self.assertTrue(self.variant.is_active)


class VariantDuplicateTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var5")
        self.variant = _make_variant("orig_v1")
        Task.objects.create(variant=self.variant, number="1", text="задание", correct_answer="42", points=2)

    def test_duplicate_creates_copy(self):
        resp = self.client.post(f"/admin/variants/{self.variant.id}/duplicate/")
        self.assertEqual(resp.status_code, 302)
        copy = Variant.objects.filter(number="orig_v1_копия").first()
        self.assertIsNotNone(copy)
        self.assertEqual(copy.tasks.count(), 1)
        task_copy = copy.tasks.first()
        self.assertEqual(task_copy.correct_answer, "42")
        self.assertEqual(task_copy.text, "задание")

    def test_duplicate_keeps_extra_task_images(self):
        task = self.variant.tasks.get()
        # only the stored names matter here, no files are written
        TaskImage.objects.create(task=task, image="tasks/second.png", order=1)
        TaskImage.objects.create(task=task, image="tasks/first.png", order=0)

        self.client.post(f"/admin/variants/{self.variant.id}/duplicate/")

        copy = Task.objects.get(variant__number="orig_v1_копия")
        self.assertEqual(
            [(extra.image.name, extra.order) for extra in copy.extra_images.all()],
            [("tasks/first.png", 0), ("tasks/second.png", 1)],
        )
        self.assertEqual(task.extra_images.count(), 2)

    def test_duplicate_twice_uses_counter(self):
        self.client.post(f"/admin/variants/{self.variant.id}/duplicate/")
        self.client.post(f"/admin/variants/{self.variant.id}/duplicate/")
        self.assertTrue(Variant.objects.filter(number="orig_v1_копия").exists())
        self.assertTrue(Variant.objects.filter(number="orig_v1_копия2").exists())


class VariantStatsTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var6")
        self.variant = _make_variant("stat_v1")
        Task.objects.create(variant=self.variant, number="1", text="q", correct_answer="1", points=1)
        self.cls = SchoolClass.objects.create(name="10А", exam_type=ExamType.OGE)
        self.student = Student(full_name="Статов Стат", school_class=self.cls)
        self.student.set_password("p")
        self.student.save()

    def test_stats_no_attempts_returns_200(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/stats/")
        self.assertEqual(resp.status_code, 200)

    def test_stats_with_attempt_shows_data(self):
        Attempt.objects.create(
            student=self.student,
            variant=self.variant,
            is_finished=True,
            score=1,
            max_score=1,
        )
        resp = self.client.get(f"/admin/variants/{self.variant.id}/stats/")
        self.assertEqual(resp.status_code, 200)


class VariantBulkTests(TestCase):
    def setUp(self):
        self.client = _admin_client(username="adm_var7")
        self.v1 = _make_variant("bulk_v1", is_active=True)
        self.v2 = _make_variant("bulk_v2", is_active=True)

    def test_bulk_toggle_hide(self):
        resp = self.client.post(
            "/admin/variants/bulk-toggle/",
            {"ids": [str(self.v1.id), str(self.v2.id)], "action": "hide"},
        )
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertFalse(Variant.objects.get(id=self.v1.id).is_active)
        self.assertFalse(Variant.objects.get(id=self.v2.id).is_active)

    def test_bulk_toggle_activate(self):
        self.v1.is_active = False
        self.v1.save()
        resp = self.client.post(
            "/admin/variants/bulk-toggle/",
            {"ids": [str(self.v1.id)], "action": "activate"},
        )
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertTrue(Variant.objects.get(id=self.v1.id).is_active)

    def test_bulk_delete_removes_variants(self):
        resp = self.client.post(
            "/admin/variants/bulk-delete/",
            {"ids": [str(self.v1.id), str(self.v2.id)]},
        )
        self.assertRedirects(resp, "/admin/variants/", fetch_redirect_response=False)
        self.assertFalse(Variant.objects.filter(id__in=[self.v1.id, self.v2.id]).exists())

    def test_bulk_delete_get_not_allowed(self):
        resp = self.client.get("/admin/variants/bulk-delete/")
        self.assertEqual(resp.status_code, 405)


class VariantPrintTests(TestCase):
    def setUp(self):
        self.client = _admin_client()
        self.variant = _make_variant("print_v")
        # created out of order to check sorting
        for number in ("20", "19.2", "2", "19.1", "1", "19"):
            Task.objects.create(
                variant=self.variant, number=number, text=f"Условие {number}", correct_answer="5"
            )

    def test_print_variant_with_dotted_task_numbers(self):
        resp = self.client.get(f"/admin/variants/{self.variant.id}/print/teacher/")

        self.assertEqual(resp.status_code, 200)
        document = Document(io.BytesIO(resp.content))
        headings = [p.text.split()[0] for p in document.paragraphs if "Условие" in p.text]
        self.assertEqual(headings, ["1.", "2.", "19.", "19.1.", "19.2.", "20."])
        answer_table = [row.cells[0].text for row in document.tables[-1].rows][1:]
        self.assertEqual(answer_table, ["1", "2", "19", "19.1", "19.2"])

    def test_print_zip_with_dotted_task_numbers(self):
        resp = self.client.post("/admin/variants/print-zip/", {"ids": [self.variant.id]})

        self.assertEqual(resp.status_code, 200)


class VariantMaxAttemptsFieldTests(TestCase):
    def setUp(self):
        self.client = _admin_client()

    def _assert_field_value(self, url, value):
        self.assertContains(self.client.get(url), f'name="max_attempts" value="{value}"')

    def test_edit_form_keeps_unlimited_attempts(self):
        variant = _make_variant("unlimited_v")
        Variant.objects.filter(id=variant.id).update(max_attempts=0)

        self._assert_field_value(f"/admin/variants/{variant.id}/edit/", 0)

    def test_edit_form_shows_saved_limit(self):
        variant = _make_variant("limited_v")
        Variant.objects.filter(id=variant.id).update(max_attempts=5)

        self._assert_field_value(f"/admin/variants/{variant.id}/edit/", 5)

    def test_add_form_suggests_three_attempts(self):
        self._assert_field_value("/admin/variants/add/", 3)
