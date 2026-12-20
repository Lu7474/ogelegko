"""Pictures of a printed variant: shared context images and extra task images."""

import io

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from docx import Document
from PIL import Image

from ..models import ExamType, Task, TaskImage, Variant
from ..services.docx_builder import build_variant_docx


def _png(color, size=(60, 40)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return ContentFile(buffer.getvalue())


# in-memory storage: the test must not write to media/ or upload to Cloudinary
@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class VariantDocxImageTests(TestCase):
    def setUp(self):
        self.variant = Variant.objects.create(number="img_v", exam_type=ExamType.OGE)

    def _task(self, number, context_image=None, context="", image=None):
        task = Task(variant=self.variant, number=number, correct_answer="1", shared_context=context)
        if context_image:
            task.shared_context_image.save(f"ctx_{number}.png", _png(context_image), save=False)
        if image:
            task.image.save(f"task_{number}.png", _png(image), save=False)
        task.save()
        return task

    def _picture_count(self):
        buffer = build_variant_docx(self.variant, include_answers=False)
        return len(Document(buffer).inline_shapes)

    def test_different_context_pictures_without_text_are_both_printed(self):
        self._task("1", context_image="red")
        self._task("6", context_image="blue")

        self.assertEqual(self._picture_count(), 2)

    def test_copies_of_one_context_picture_are_printed_once(self):
        for number in ("1", "2", "3"):
            self._task(number, context_image="red")

        self.assertEqual(self._picture_count(), 1)

    def test_context_picture_with_text_is_printed_once_per_text(self):
        for number in ("1", "2"):
            self._task(number, context_image="red", context="Общий текст")

        self.assertEqual(self._picture_count(), 1)

    def test_extra_task_pictures_are_printed(self):
        task = self._task("7", image="green")
        for order, color in enumerate(("yellow", "black")):
            extra = TaskImage(task=task, order=order)
            extra.image.save(f"extra_{order}.png", _png(color))
            extra.save()

        self.assertEqual(self._picture_count(), 3)
