import re

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Coalesce

from .exam_spec import EXAMS


def validate_image_size(image):
    if image.size > 5 * 1024 * 1024:
        raise ValidationError("Изображение не должно превышать 5 МБ.")
    try:
        from PIL import Image

        img = Image.open(image)
        img.verify()
        image.seek(0)
    except Exception:
        raise ValidationError("Загруженный файл не является изображением.")


class ExamType(models.TextChoices):
    OGE = "oge", "ОГЭ"
    EGE_PROFILE = "ege_profile", "ЕГЭ профиль"
    EGE_BASE = "ege_base", "ЕГЭ база"


class TaskSource(models.TextChoices):
    FIPI = "fipi", "ФИПИ"
    SDAMGIA = "sdamgia", "СдамГИА"
    PRINT_SOLVE = "print_solve", "Распечатай и реши"
    DINAMIKA = "dinamika", "Динамика"
    MANUAL = "manual", "Вручную"


class SchoolClass(models.Model):
    name = models.CharField("Название", max_length=20, unique=True)
    exam_type = models.CharField("Тип экзамена", max_length=20, choices=ExamType.choices)
    is_active = models.BooleanField("Активен", default=True)

    class Meta:
        verbose_name = "Класс"
        verbose_name_plural = "Классы"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_exam_type_display()})"


class Student(models.Model):
    full_name = models.CharField("ФИО", max_length=255)
    password_hash = models.CharField("Пароль (хэш)", max_length=255)
    school_class = models.ForeignKey(
        SchoolClass, on_delete=models.CASCADE, verbose_name="Класс", related_name="students"
    )
    session_key = models.CharField("Ключ сессии", max_length=255, blank=True, null=True, db_index=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Ученик"
        verbose_name_plural = "Ученики"
        ordering = ["school_class", "full_name"]
        unique_together = [("school_class", "full_name")]

    def __str__(self):
        return f"{self.full_name} ({self.school_class.name})"

    def set_password(self, raw_password):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password_hash)

    @property
    def exam_type(self):
        return self.school_class.exam_type


class Variant(models.Model):
    number = models.CharField("Номер варианта", max_length=100, unique=True)
    exam_type = models.CharField("Тип экзамена", max_length=20, choices=ExamType.choices)
    is_active = models.BooleanField("Активен", default=True)
    max_attempts = models.PositiveIntegerField(
        "Макс. попыток",
        default=3,
        help_text="0 = без ограничений",
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Вариант"
        verbose_name_plural = "Варианты"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Вариант {self.number} ({self.get_exam_type_display()})"

    @property
    def duration_minutes(self):
        spec = EXAMS.get(self.exam_type)
        return spec.duration_minutes if spec else 235


class Task(models.Model):
    variant = models.ForeignKey(
        Variant, on_delete=models.CASCADE, verbose_name="Вариант", related_name="tasks"
    )
    number = models.CharField("Номер задания", max_length=20)
    text = models.TextField("Текст задания", blank=True)
    image = models.ImageField(
        "Изображение", upload_to="tasks/", blank=True, null=True, validators=[validate_image_size]
    )
    correct_answer = models.CharField("Правильный ответ", max_length=255)
    source = models.CharField(
        "Источник", max_length=20, choices=TaskSource.choices, default=TaskSource.MANUAL
    )
    points = models.PositiveIntegerField("Баллы", default=1)
    manual_grading = models.BooleanField("Ручная проверка", default=False)
    no_student_input = models.BooleanField(
        "Без поля ответа",
        default=False,
        help_text="Задание решается на бумаге — студент ничего не вводит (напр. ОГЭ 20–25)",
    )
    shared_context = models.TextField("Общее условие", blank=True)
    shared_context_image = models.ImageField(
        "Изображение общего условия",
        upload_to="contexts/",
        blank=True,
        null=True,
        validators=[validate_image_size],
    )

    class Meta:
        verbose_name = "Задание"
        verbose_name_plural = "Задания"
        ordering = ["variant", "id"]
        unique_together = ["variant", "number"]

    def __str__(self):
        return f"Вариант {self.variant.number}, задание {self.number}"

    @property
    def answer_hint(self):
        """Подсказка формата ответа на основе правильного ответа."""
        if self.manual_grading:
            return ""
        a = self.correct_answer.strip()
        if not a or a.startswith("Критерии"):
            return ""
        if re.match(r"^-?\d+$", a):
            return "Целое число"
        if re.match(r"^-?\d+[.,]\d+$", a):
            return "Десятичная дробь (через запятую)"
        if re.match(r"^[\d;]+$", a) and ";" in a:
            return "Последовательность чисел через ;"
        if "π" in a:
            return "Введите число без π (например, вместо 27π пишите 27)"
        return ""


# Variants made by "repeat mistakes" are named with this prefix (see student.retry_mistakes)
REVIEW_VARIANT_PREFIX = "ошибки_"


def _solved(answers):
    # a task graded with only part of its points is not counted as solved
    return answers.filter(is_correct=True).exclude(awarded_points__lt=models.F("task__points"))


def _count_of(queryset, group_by):
    counted = queryset.order_by().values(group_by).annotate(n=models.Count("pk")).values("n")
    return Coalesce(models.Subquery(counted), 0)


class AttemptQuerySet(models.QuerySet):
    def exclude_review(self):
        """Drop "repeat mistakes" attempts: they are training, not exams."""
        return self.exclude(variant__number__startswith=REVIEW_VARIANT_PREFIX)

    def with_counts(self):
        """For lists of attempts: the counters come with the list, not one query per row."""
        answers = Answer.objects.filter(attempt=models.OuterRef("pk"))
        tasks = Task.objects.filter(variant=models.OuterRef("variant_id"))
        return self.annotate(
            correct_total=_count_of(_solved(answers), "attempt"),
            task_total=_count_of(tasks, "variant"),
            pending_total=_count_of(answers.filter(is_correct__isnull=True), "attempt"),
        )


class Attempt(models.Model):
    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, verbose_name="Ученик", related_name="attempts"
    )
    variant = models.ForeignKey(
        Variant, on_delete=models.CASCADE, verbose_name="Вариант", related_name="attempts"
    )
    started_at = models.DateTimeField("Начало", auto_now_add=True)
    finished_at = models.DateTimeField("Конец", blank=True, null=True)
    is_finished = models.BooleanField("Завершена", default=False)
    score = models.PositiveIntegerField("Первичный балл", default=0)
    max_score = models.PositiveIntegerField("Максимальный балл", default=0)
    grade = models.CharField("Оценка", max_length=20, blank=True)

    objects = AttemptQuerySet.as_manager()

    class Meta:
        verbose_name = "Попытка"
        verbose_name_plural = "Попытки"
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["student", "variant"])]

    def __str__(self):
        return f"{self.student.full_name} — Вариант {self.variant.number} ({self.started_at:%d.%m.%Y %H:%M})"

    @property
    def duration_seconds(self):
        if self.finished_at and self.started_at:
            return int((self.finished_at - self.started_at).total_seconds())
        return None

    @property
    def duration_display(self):
        s = self.duration_seconds
        if s is None:
            return "—"
        hours, remainder = divmod(s, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}ч {minutes}мин"
        return f"{minutes}мин {seconds}сек"

    # the *_total attributes are set by AttemptQuerySet.with_counts()
    @property
    def correct_count(self):
        if hasattr(self, "correct_total"):
            return self.correct_total
        return _solved(self.answers).count()

    @property
    def total_count(self):
        if hasattr(self, "task_total"):
            return self.task_total
        return self.variant.tasks.count()

    @property
    def percentage(self):
        if self.max_score == 0:
            return 0
        return round(self.score / self.max_score * 100)

    @property
    def is_review(self):
        return self.variant.number.startswith(REVIEW_VARIANT_PREFIX)

    @property
    def pending_answers_count(self):
        """Answers still waiting for the teacher."""
        if hasattr(self, "pending_total"):
            return self.pending_total
        return self.answers.filter(is_correct__isnull=True).count()

    @property
    def is_preliminary(self):
        """The grade can still grow: part of the work is not checked yet."""
        return not self.is_review and self.pending_answers_count > 0

    @property
    def grade_label(self):
        """Grade to show; a training attempt has none, even if one was stored earlier."""
        return "тренировка" if self.is_review else self.grade


class CatalogImportSession(models.Model):
    """История импортов в каталог."""

    source = models.CharField("Источник", max_length=20, choices=TaskSource.choices)
    url = models.TextField("URL", blank=True)
    proj_guid = models.CharField("GUID проекта ФИПИ", max_length=64, blank=True)
    status = models.CharField("Статус", max_length=20, default="running")
    tasks_added = models.PositiveIntegerField("Добавлено", default=0)
    tasks_skipped = models.PositiveIntegerField("Пропущено", default=0)
    tasks_duplicate = models.PositiveIntegerField("Дублей", default=0)
    created_at = models.DateTimeField("Дата", auto_now_add=True)
    notes = models.TextField("Заметки", blank=True)

    class Meta:
        verbose_name = "Сессия импорта"
        verbose_name_plural = "Сессии импорта"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_source_display()} — {self.created_at:%d.%m.%Y %H:%M} (+{self.tasks_added})"

    @property
    def url_short(self):
        return self.url[:80] + "…" if len(self.url) > 80 else self.url


class ImportJob(models.Model):
    """A background import: what its status page shows (see services/jobs.py)."""

    id = models.CharField(primary_key=True, max_length=36)
    status = models.CharField("Статус", max_length=20, default="running")
    data = models.JSONField("Данные", default=dict)
    session = models.ForeignKey(
        CatalogImportSession, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs"
    )
    updated_at = models.DateTimeField("Изменена", auto_now=True)

    class Meta:
        verbose_name = "Фоновая задача"
        verbose_name_plural = "Фоновые задачи"


class CatalogTask(models.Model):
    """Задание в каталоге — независимо от конкретного варианта."""

    task_number = models.IntegerField(
        "Номер задания", null=True, blank=True, help_text="1–25, пусто = не определено"
    )
    exam_type = models.CharField("Тип экзамена", max_length=20, choices=ExamType.choices)
    text = models.TextField("Текст задания", blank=True)
    image = models.ImageField(
        "Изображение", upload_to="catalog/", blank=True, null=True, validators=[validate_image_size]
    )
    correct_answer = models.CharField("Правильный ответ", max_length=255, blank=True)
    source = models.CharField(
        "Источник", max_length=20, choices=TaskSource.choices, default=TaskSource.MANUAL
    )
    points = models.PositiveIntegerField("Баллы", default=1)
    manual_grading = models.BooleanField("Ручная проверка", default=False)
    no_student_input = models.BooleanField(
        "Без поля ответа",
        default=False,
        help_text="Задание решается на бумаге — студент ничего не вводит (напр. ОГЭ 20–25)",
    )
    shared_context = models.TextField("Общее условие", blank=True)
    shared_context_image = models.ImageField(
        "Изображение общего условия",
        upload_to="contexts/",
        blank=True,
        null=True,
        validators=[validate_image_size],
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    sdamgia_id = models.CharField("ID СдамГИА", max_length=20, blank=True, null=True, unique=True)
    fipi_guid = models.CharField("GUID ФИПИ", max_length=64, blank=True, null=True, unique=True)
    text_hash = models.CharField("Хэш текста", max_length=32, blank=True, null=True, db_index=True)
    import_session = models.ForeignKey(
        CatalogImportSession,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks",
        verbose_name="Сессия импорта",
    )

    class Meta:
        verbose_name = "Задание каталога"
        verbose_name_plural = "Задания каталога"
        ordering = ["task_number", "-created_at"]

    def __str__(self):
        num = f"№{self.task_number}" if self.task_number else "Без номера"
        return f"[Каталог] {num} ({self.get_exam_type_display()})"

    @property
    def text_preview(self):
        plain = re.sub(r"<[^>]+>", " ", self.text or "").strip()
        return plain[:120] + "…" if len(plain) > 120 else plain

    @staticmethod
    def compute_hash(text):
        import hashlib

        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip().lower()
        return hashlib.md5(plain.encode("utf-8")).hexdigest() if plain else None


class TaskImage(models.Model):
    """Дополнительные изображения к заданию варианта."""

    task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="extra_images", verbose_name="Задание"
    )
    image = models.ImageField("Изображение", upload_to="tasks/", validators=[validate_image_size])
    order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        verbose_name = "Доп. изображение"
        verbose_name_plural = "Доп. изображения"
        ordering = ["order"]


class CatalogTaskImage(models.Model):
    """Дополнительные изображения к заданию каталога."""

    task = models.ForeignKey(
        CatalogTask, on_delete=models.CASCADE, related_name="extra_images", verbose_name="Задание каталога"
    )
    image = models.ImageField("Изображение", upload_to="catalog/", validators=[validate_image_size])
    order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        verbose_name = "Доп. изображение каталога"
        verbose_name_plural = "Доп. изображения каталога"
        ordering = ["order"]


class Answer(models.Model):
    attempt = models.ForeignKey(
        Attempt, on_delete=models.CASCADE, verbose_name="Попытка", related_name="answers"
    )
    task = models.ForeignKey(Task, on_delete=models.CASCADE, verbose_name="Задание", related_name="answers")
    student_answer = models.TextField("Ответ ученика", blank=True)
    is_correct = models.BooleanField("Правильно", default=False, null=True, blank=True)
    awarded_points = models.IntegerField("Начислено баллов", null=True, blank=True)

    class Meta:
        verbose_name = "Ответ"
        verbose_name_plural = "Ответы"
        unique_together = ["attempt", "task"]

    @property
    def is_partial(self):
        """Graded by the teacher with some, but not all, of the points."""
        return self.awarded_points is not None and 0 < self.awarded_points < self.task.points

    def __str__(self):
        return f"Задание {self.task.number}: {self.student_answer} ({'✓' if self.is_correct else '✗'})"
