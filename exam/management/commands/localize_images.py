"""Copies the СдамГИА pictures of the tasks imported earlier to our storage."""

from django.core.management.base import BaseCommand
from django.db.models import Q

from ...models import CatalogTask, Task
from ...parsers.sdamgia import SdamgiaParser
from ...services.task_pictures import localize_pictures


class Command(BaseCommand):
    help = "Скачать картинки заданий с СдамГИА и заменить ссылки в тексте (можно запускать повторно)"

    def handle(self, *args, **options):
        session = SdamgiaParser()._session()
        failed = set()
        linked = Q(text__contains="sdamgia.ru") | Q(shared_context__contains="sdamgia.ru")

        for model in (Task, CatalogTask):
            changed = 0
            for task in model.objects.filter(linked):
                text, missed_in_text = localize_pictures(task.text, session)
                context, missed_in_context = localize_pictures(task.shared_context, session)
                failed.update(missed_in_text + missed_in_context)
                if (text, context) != (task.text, task.shared_context):
                    model.objects.filter(pk=task.pk).update(text=text, shared_context=context)
                    changed += 1
            self.stdout.write(f"{model._meta.verbose_name_plural}: изменено {changed}")

        for address in sorted(failed):
            self.stdout.write(f"Не скачано: {address}")
