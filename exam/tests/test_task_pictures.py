"""After the exam the whole task must be visible: shared condition and every picture."""

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from ..models import Answer, Attempt, ExamType, SchoolClass, Student, Task, TaskImage, Variant

PICTURES = ("contexts/plan.png", "tasks/main.png", "tasks/extra.png")


# pages only need the stored names; in-memory storage keeps Cloudinary out of the test
@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class TaskPicturesAfterExamTests(TestCase):
    def setUp(self):
        school_class = SchoolClass.objects.create(name="9К", exam_type=ExamType.OGE)
        student = Student(full_name="Картинкин Коля", school_class=school_class)
        student.set_password("pass")
        student.save()
        variant = Variant.objects.create(number="pic_v", exam_type=ExamType.OGE)
        task = Task.objects.create(
            variant=variant,
            number="3",
            text="Найдите площадь дома",
            correct_answer="24",
            shared_context="На плане участок",
            shared_context_image="contexts/plan.png",
            image="tasks/main.png",
        )
        TaskImage.objects.create(task=task, image="tasks/extra.png")
        self.attempt = Attempt.objects.create(student=student, variant=variant, is_finished=True, max_score=1)
        Answer.objects.create(attempt=self.attempt, task=task, student_answer="10", is_correct=False)

        self.client.post("/login/", {"full_name": "Картинкин Коля", "password": "pass"})
        User.objects.create_user("admin_pic", password="pass", is_staff=True)
        self.admin = Client()
        self.admin.login(username="admin_pic", password="pass")

    def _assert_whole_task_shown(self, resp):
        self.assertContains(resp, "На плане участок")
        for name in PICTURES:
            self.assertContains(resp, name)

    def test_mistakes_review_shows_whole_task(self):
        self._assert_whole_task_shown(self.client.get(f"/results/{self.attempt.id}/"))

    def test_attempt_view_shows_whole_task(self):
        self._assert_whole_task_shown(self.client.get(f"/attempt/{self.attempt.id}/"))

    def test_teacher_sees_whole_task(self):
        self._assert_whole_task_shown(self.admin.get(f"/admin/attempts/{self.attempt.id}/"))
