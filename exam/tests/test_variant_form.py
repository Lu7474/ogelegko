"""The variant form: a rejected save must not lose what the teacher typed."""

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, Variant


def _task_fields(number, **values):
    fields = {"text": "", "answer": "", "source": "manual", "points": "1"} | values
    return {f"task_{number}_{name}": value for name, value in fields.items()}


class RejectedFormKeepsInputTests(TestCase):
    def setUp(self):
        User.objects.create_user("admin_vf", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="admin_vf", password="pass")
        Variant.objects.create(number="taken", exam_type=ExamType.OGE)
        self.variant = Variant.objects.create(number="mine", exam_type=ExamType.OGE, max_attempts=3)
        for number in ("1", "2"):
            Task.objects.create(
                variant=self.variant, number=number, text=f"сохранённый {number}", correct_answer="1"
            )

    def _post_new(self, **extra):
        data = {"number": "taken", "exam_type": ExamType.EGE_BASE, "max_attempts": "7"}
        data |= _task_fields(1, text="первый набранный", answer="11")
        data |= _task_fields(2, text="второй набранный", answer="22", points="2")
        return self.client.post("/admin/variants/add/", data | extra)

    def _assert_values(self, resp, *names_and_values):
        page = resp.content.decode()
        for value in names_and_values:
            self.assertIn(value, page)

    def test_new_variant_with_taken_number_keeps_everything(self):
        resp = self._post_new()

        self.assertContains(resp, "уже существует")
        self._assert_values(
            resp,
            'name="number" value="taken"',
            'name="max_attempts" value="7"',
            f'value="{ExamType.EGE_BASE}" selected',
            "первый набранный",
            "второй набранный",
            'name="task_1_answer" value="11"',
            'name="task_2_answer" value="22"',
            'name="task_2_points" value="2"',
        )

    def test_edit_with_taken_number_keeps_the_edits(self):
        data = {"number": "taken", "exam_type": ExamType.OGE, "max_attempts": "0"}
        data |= _task_fields(1, text="переписанный", answer="99")

        resp = self.client.post(f"/admin/variants/{self.variant.id}/edit/", data)

        self._assert_values(
            resp, 'name="number" value="taken"', 'name="max_attempts" value="0"', "переписанный"
        )
        self.assertNotContains(resp, "сохранённый 1")
        # task 2 was removed in the form and stays removed until a successful save
        self.assertNotContains(resp, 'name="task_2_answer"')
        self.assertEqual(self.variant.tasks.count(), 2)

    def test_refused_deletion_brings_the_task_back_and_keeps_edits(self):
        student = Student.objects.create(
            full_name="Ученик", school_class=SchoolClass.objects.create(name="9В", exam_type=ExamType.OGE)
        )
        attempt = Attempt.objects.create(student=student, variant=self.variant, is_finished=True)
        Answer.objects.create(attempt=attempt, task=self.variant.tasks.get(number="2"))
        data = {"number": "mine", "exam_type": ExamType.OGE, "max_attempts": "3"}
        data |= _task_fields(1, text="переписанный", answer="99")

        resp = self.client.post(f"/admin/variants/{self.variant.id}/edit/", data)

        self.assertContains(resp, "Нельзя удалить задания")
        self._assert_values(resp, "переписанный", "сохранённый 2", 'name="task_2_answer"')

    def test_lost_files_are_mentioned(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        resp = self._post_new(task_1_image=SimpleUploadedFile("a.png", b"x"))

        self.assertContains(resp, "прикрепите заново")
