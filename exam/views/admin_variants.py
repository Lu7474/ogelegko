import io
import logging
import re
import threading
import uuid
import zipfile
from urllib.parse import urlsplit

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from ..models import (
    REVIEW_VARIANT_PREFIX,
    Answer,
    Attempt,
    ExamType,
    Task,
    TaskImage,
    TaskSource,
    Variant,
)
from ..parsers.sdamgia import sanitize_html
from ..services.docx_builder import build_variant_docx
from .admin_base import _paginate, _safe_int, admin_required

logger = logging.getLogger(__name__)

_JOB_TTL = 7200  # 2 часа


# ===== ВАРИАНТЫ =====


@admin_required
def variant_list(request):
    exam_filter = request.GET.get("exam_type", "oge")
    variants = Variant.objects.exclude(number__startswith="ошибки_").annotate(
        task_count=Count("tasks", distinct=True),
        attempts_count=Count("attempts", filter=Q(attempts__is_finished=True), distinct=True),
    )
    if exam_filter and exam_filter in dict(ExamType.choices):
        variants = variants.filter(exam_type=exam_filter)
    variants = variants.order_by("-created_at", "-id")
    page_obj = _paginate(request, variants)

    return render(
        request,
        "admin/variants.html",
        {
            "variants": page_obj,
            "page_obj": page_obj,
            "exam_types": ExamType.choices,
            "exam_filter": exam_filter,
        },
    )


def _back_to_list(request):
    """The list page an action was started from: the page number and the filter are kept."""
    referer = request.META.get("HTTP_REFERER", "")
    if url_has_allowed_host_and_scheme(referer, {request.get_host()}, request.is_secure()) and urlsplit(
        referer
    ).path == reverse("admin_variants"):
        return redirect(referer)
    return redirect("admin_variants")


def _form_numbers(request):
    """Task numbers of the posted form, in form order. They are strings: "19.1" is one too."""
    return [m.group(1) for key in request.POST for m in [re.match(r"^task_(.+)_answer$", key)] if m]


def _tasks_from_form(request, variant=None):
    """Unsaved tasks made of the posted values, to show the form again after a refused save."""
    saved = {task.number: task for task in variant.tasks.all()} if variant else {}
    tasks = []
    for number in _form_numbers(request):
        task = Task(
            number=number,
            text=request.POST.get(f"task_{number}_text", ""),
            correct_answer=request.POST.get(f"task_{number}_answer", ""),
            source=request.POST.get(f"task_{number}_source", "manual"),
            points=request.POST.get(f"task_{number}_points", "1"),
            manual_grading=bool(request.POST.get(f"task_{number}_manual_grading")),
            shared_context=request.POST.get(f"task_{number}_shared_context", ""),
        )
        if number in saved:
            task.image = saved[number].image
            task.shared_context_image = saved[number].shared_context_image
        tasks.append(task)
    return tasks


def _with_refused_deletions(variant, form_tasks):
    """Put back the tasks whose removal was refused, keeping the saved order."""
    posted = {task.number: task for task in form_tasks}
    tasks = [posted.pop(task.number, task) for task in variant.tasks.order_by("id")]
    return tasks + list(posted.values())


def _missing_answer_error(request, saved_numbers=()):
    """Refuse tasks that would be dropped silently: filled in, but no answer and no manual grading."""
    missing = []
    for number in _form_numbers(request):
        field = f"task_{number}_"
        if request.POST.get(field + "answer", "").strip() or request.POST.get(field + "manual_grading"):
            continue
        filled = (
            number in saved_numbers
            or request.POST.get(field + "text", "").strip()
            or request.POST.get(field + "shared_context", "").strip()
            or request.FILES.get(field + "image")
            or request.FILES.get(field + "shared_context_image")
        )
        if filled:  # an untouched new block is simply skipped
            missing.append(number)
    if not missing:
        return ""
    return f"Задания без ответа: №{', '.join(missing)}. Введите ответ или отметьте «Ручная проверка»"


def _lost_files_note(request):
    # a browser does not send chosen files back, the teacher has to pick them again
    return ". Выбранные картинки прикрепите заново" if request.FILES else ""


def _save_variant_tasks(variant, request):
    """Сохраняет задания варианта из POST-данных (для новых вариантов)."""
    indices = sorted(int(number) for number in _form_numbers(request) if number.isdigit())
    for task_index in indices:
        text = sanitize_html(request.POST.get(f"task_{task_index}_text", "").strip())
        answer = request.POST.get(f"task_{task_index}_answer", "").strip()
        source = request.POST.get(f"task_{task_index}_source", "manual")
        points = _safe_int(request.POST.get(f"task_{task_index}_points", "1"), default=1)
        manual_grading = bool(request.POST.get(f"task_{task_index}_manual_grading"))
        image = request.FILES.get(f"task_{task_index}_image")
        shared_context = sanitize_html(request.POST.get(f"task_{task_index}_shared_context", "").strip())
        shared_context_image = request.FILES.get(f"task_{task_index}_shared_context_image")

        if points < 1:
            points = 1
        if source not in dict(TaskSource.choices):
            source = "manual"

        if answer or manual_grading:
            task = Task(
                variant=variant,
                number=task_index,
                text=text,
                correct_answer=answer,
                source=source,
                points=points,
                manual_grading=manual_grading,
                shared_context=shared_context,
            )
            if image:
                task.image = image
            if shared_context_image:
                task.shared_context_image = shared_context_image
            task.save()


def _update_variant_tasks(variant, request):
    """Обновляет задания существующего варианта без удаления (сохраняет ответы учеников)."""
    form_numbers = _form_numbers(request)
    task_numbers_in_form = {
        n
        for n in form_numbers
        if request.POST.get(f"task_{n}_answer", "").strip() or request.POST.get(f"task_{n}_manual_grading")
    }

    # Must run before any write: a rejected form must not change the tasks.
    to_delete = variant.tasks.exclude(number__in=task_numbers_in_form)
    if to_delete.filter(answers__attempt__is_finished=True).exists():
        return "Нельзя удалить задания, по которым уже есть завершённые попытки. Сначала удалите все попытки по этому варианту."
    to_delete.delete()

    for task_index in form_numbers:
        text = sanitize_html(request.POST.get(f"task_{task_index}_text", "").strip())
        answer = request.POST.get(f"task_{task_index}_answer", "").strip()
        source = request.POST.get(f"task_{task_index}_source", "manual")
        points = _safe_int(request.POST.get(f"task_{task_index}_points", "1"), default=1)
        manual_grading = bool(request.POST.get(f"task_{task_index}_manual_grading"))
        image = request.FILES.get(f"task_{task_index}_image")
        shared_context = sanitize_html(request.POST.get(f"task_{task_index}_shared_context", "").strip())
        shared_context_image = request.FILES.get(f"task_{task_index}_shared_context_image")

        if points < 1:
            points = 1
        if source not in dict(TaskSource.choices):
            source = "manual"

        if answer or manual_grading:
            task, _ = Task.objects.update_or_create(
                variant=variant,
                number=task_index,
                defaults={
                    "text": text,
                    "correct_answer": answer,
                    "source": source,
                    "points": points,
                    "manual_grading": manual_grading,
                    "shared_context": shared_context,
                },
            )
            if image:
                task.image = image
                task.save(update_fields=["image"])
            if shared_context_image:
                task.shared_context_image = shared_context_image
                task.save(update_fields=["shared_context_image"])

    return None


@admin_required
def variant_add(request):
    error = ""
    values = {"number": "", "exam_type": ExamType.OGE, "max_attempts": 3}
    tasks = []
    if request.method == "POST":
        number = request.POST.get("number", "").strip()
        exam_type = request.POST.get("exam_type", "")
        max_attempts = _safe_int(request.POST.get("max_attempts", "3"), default=3)

        if not number:
            error = "Введите номер варианта"
        elif exam_type not in dict(ExamType.choices):
            error = "Выберите тип экзамена"
        else:
            error = _missing_answer_error(request)
        if not error:
            try:
                variant = Variant.objects.create(
                    number=number, exam_type=exam_type, max_attempts=max_attempts
                )
                _save_variant_tasks(variant, request)
                return redirect("admin_variants")
            except IntegrityError:
                error = f"Вариант с номером '{number}' уже существует"

        error += _lost_files_note(request)
        values, tasks = request.POST, _tasks_from_form(request)

    return render(
        request,
        "admin/variant_form.html",
        {
            "values": values,
            "tasks": tasks,
            "exam_types": ExamType.choices,
            "sources": TaskSource.choices,
            "error": error,
        },
    )


@admin_required
def variant_edit(request, variant_id):
    variant = get_object_or_404(Variant, id=variant_id)
    tasks = variant.tasks.order_by("id")
    values = variant
    error = ""

    if request.method == "POST":
        deletion_refused = False
        number = request.POST.get("number", "").strip()
        exam_type = request.POST.get("exam_type", variant.exam_type)
        max_attempts = _safe_int(request.POST.get("max_attempts", "3"), default=3)

        if not number:
            error = "Введите номер варианта"
        else:
            saved_numbers = set(variant.tasks.values_list("number", flat=True))
            error = _missing_answer_error(request, saved_numbers)
        if not error:
            try:
                variant.number = number
                variant.exam_type = exam_type
                variant.max_attempts = max_attempts
                with transaction.atomic():
                    variant.save()
                    error = _update_variant_tasks(variant, request)
                    if error:
                        deletion_refused = True
                        transaction.set_rollback(True)
                if not error:
                    return redirect("admin_variants")
            except IntegrityError:
                error = f"Вариант с номером '{number}' уже существует"

        error += _lost_files_note(request)
        variant.refresh_from_db()  # the refused values must not leak into the heading
        values, tasks = request.POST, _tasks_from_form(request, variant)
        if deletion_refused:
            tasks = _with_refused_deletions(variant, tasks)

    return render(
        request,
        "admin/variant_form.html",
        {
            "variant": variant,
            "values": values,
            "tasks": tasks,
            "exam_types": ExamType.choices,
            "sources": TaskSource.choices,
            "error": error,
        },
    )


@admin_required
@require_POST
def variant_toggle(request, variant_id):
    variant = get_object_or_404(Variant, id=variant_id)
    variant.is_active = not variant.is_active
    variant.save(update_fields=["is_active"])
    return _back_to_list(request)


@admin_required
@require_POST
def variant_duplicate(request, variant_id):
    original = get_object_or_404(Variant, id=variant_id)
    copy_number = f"{original.number}_копия"
    counter = 1
    while Variant.objects.filter(number=copy_number).exists():
        counter += 1
        copy_number = f"{original.number}_копия{counter}"

    new_variant = Variant.objects.create(
        number=copy_number,
        exam_type=original.exam_type,
        max_attempts=original.max_attempts,
    )
    for task in original.tasks.all():
        new_task = Task.objects.create(
            variant=new_variant,
            number=task.number,
            text=task.text,
            image=task.image,
            correct_answer=task.correct_answer,
            source=task.source,
            points=task.points,
            manual_grading=task.manual_grading,
            no_student_input=task.no_student_input,
            shared_context=task.shared_context,
            shared_context_image=task.shared_context_image,
        )
        # the copy points to the same files, like the two pictures above
        for extra in task.extra_images.all():
            TaskImage.objects.create(task=new_task, image=extra.image, order=extra.order)
    return redirect("admin_variant_edit", variant_id=new_variant.id)


def _with_review_variants(ids):
    """The variants plus the "repeat mistakes" variants made from their attempts, however deep."""
    reviews = {}  # attempt id (the tail of the name) -> review variant id
    for review_id, number in Variant.objects.filter(number__startswith=REVIEW_VARIANT_PREFIX).values_list(
        "id", "number"
    ):
        tail = number.rsplit("_", 1)[-1]
        if tail.isdigit():
            reviews[int(tail)] = review_id

    found = set(ids)
    frontier = set(found)
    while frontier:
        attempts = Attempt.objects.filter(variant_id__in=frontier).values_list("id", flat=True)
        frontier = {reviews[a] for a in attempts if a in reviews} - found
        found |= frontier
    return Variant.objects.filter(id__in=found)


@admin_required
@require_POST
def variant_delete(request, variant_id):
    variant = get_object_or_404(Variant, id=variant_id)
    logger.info(
        "Администратор %s удалил вариант ID=%d ('%s')",
        request.user.username,
        variant.id,
        variant.number,
    )
    _with_review_variants([variant.id]).delete()
    return _back_to_list(request)


# ===== ИМПОРТ ВАРИАНТА =====


def _run_import_job(job_id, url, variant_number):
    """Фоновый поток для импорта варианта."""
    try:
        from ..parsers.sdamgia import import_variant_from_sdamgia

        variant, parse_errors = import_variant_from_sdamgia(url, variant_number=variant_number or None)
        cache.set(
            f"vjob:{job_id}",
            {
                "status": "done",
                "variant_id": variant.id if variant else None,
                "errors": parse_errors,
            },
            _JOB_TTL,
        )
    except Exception as e:
        logger.exception("Ошибка импорта варианта")
        cache.set(
            f"vjob:{job_id}",
            {"status": "error", "variant_id": None, "errors": [str(e)]},
            _JOB_TTL,
        )
    finally:
        from django.db import connection

        connection.close()


@admin_required
def variant_import(request):
    """Импорт варианта с sdamgia.ru."""
    if request.method == "POST":
        url = request.POST.get("url", "").strip()
        variant_number = request.POST.get("variant_number", "").strip()

        errors = []
        if not url:
            errors.append("Введите URL варианта")
        elif "sdamgia.ru" not in url:
            errors.append("Поддерживается только sdamgia.ru (Решу ОГЭ / Решу ЕГЭ)")

        if errors:
            return render(request, "admin/variant_import.html", {"errors": errors})

        job_id = str(uuid.uuid4())
        cache.set(f"vjob:{job_id}", {"status": "running", "variant_id": None, "errors": []}, _JOB_TTL)
        threading.Thread(target=_run_import_job, args=(job_id, url, variant_number), daemon=True).start()
        return redirect("admin_variant_import_status", job_id=job_id)

    return render(request, "admin/variant_import.html", {"errors": []})


@admin_required
def variant_import_status(request, job_id):
    """Страница/API опроса статуса импорта."""
    job = cache.get(f"vjob:{job_id}") or {
        "status": "unknown",
        "variant_id": None,
        "errors": ["Задание не найдено"],
    }

    if request.GET.get("json"):
        return JsonResponse(job)

    variant = None
    if job["status"] == "done" and job.get("variant_id"):
        variant = Variant.objects.filter(id=job["variant_id"]).first()

    return render(
        request,
        "admin/variant_import_status.html",
        {"job_id": job_id, "job": job, "variant": variant},
    )


@admin_required
def variant_stats(request, variant_id):
    variant = get_object_or_404(Variant, id=variant_id)
    attempts = (
        Attempt.objects.filter(variant=variant, is_finished=True)
        .select_related("student", "student__school_class", "variant")
        .with_counts()
        .order_by("-finished_at")
    )

    avg_percentage = None
    if attempts.exists():
        percentages = [a.percentage for a in attempts]
        avg_percentage = round(sum(percentages) / len(percentages))

    tasks = list(variant.tasks.order_by("id"))
    counts_map = {
        c["task_id"]: c
        # answers waiting for manual grading are left out until the teacher grades them
        for c in Answer.objects.filter(
            task_id__in=[t.id for t in tasks], attempt__is_finished=True, is_correct__isnull=False
        )
        .values("task_id")
        .annotate(total=Count("id"), correct=Count("id", filter=Q(is_correct=True)))
    }
    task_stats = []
    for task in tasks:
        c = counts_map.get(task.id, {"total": 0, "correct": 0})
        pct = round(c["correct"] / c["total"] * 100) if c["total"] > 0 else 0
        task_stats.append({"task": task, "correct": c["correct"], "total": c["total"], "percentage": pct})

    return render(
        request,
        "admin/variant_stats.html",
        {
            "variant": variant,
            "attempts": attempts,
            "avg_percentage": avg_percentage,
            "task_stats": task_stats,
        },
    )


# ===== ПЕЧАТЬ ВАРИАНТА (DOCX) =====

# DOCX rendering logic lives in services/docx_builder.py


def _print_name(variant, include_answers):
    """File name of a printed variant; the one with answers must not look like a handout."""
    mark = " (с ответами)" if include_answers else ""
    return f"{variant.number.replace('/', '-')} вариант{mark}.docx"


@admin_required
def variant_print_docx(request, variant_id, mode):
    """Скачать docx: mode='teacher' (с ответами) или 'student' (без)."""
    variant = get_object_or_404(Variant, id=variant_id)
    include_answers = mode == "teacher"

    buf = build_variant_docx(variant, include_answers=include_answers)

    response = HttpResponse(
        buf,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = content_disposition_header(True, _print_name(variant, include_answers))
    return response


@admin_required
@require_POST
def variants_print_zip(request):
    """Скачать ZIP с DOCX-файлами для выбранных вариантов."""
    ids = request.POST.getlist("ids")
    if not ids:
        return HttpResponse("Не выбрано ни одного варианта", status=400)

    variants = Variant.objects.filter(id__in=ids)
    if not variants.exists():
        return HttpResponse("Варианты не найдены", status=404)

    numbers = [v.number for v in variants]
    zip_name = ", ".join(n.replace("/", "-") for n in numbers) + " (с ответами).zip"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for variant in variants:
            docx_buf = build_variant_docx(variant, include_answers=True)
            zf.writestr(_print_name(variant, include_answers=True), docx_buf.read())

    buf.seek(0)
    response = HttpResponse(buf, content_type="application/zip")
    response["Content-Disposition"] = content_disposition_header(True, zip_name)
    return response


@admin_required
@require_POST
def variants_archive_export(request):
    """Скачать переносимый ZIP-архив выбранных (или всех) вариантов."""
    from datetime import datetime

    from django.contrib import messages
    from django.http import FileResponse

    from ..services.variant_archive import export_variants_to_zip

    ids = request.POST.getlist("ids")
    if ids:
        variants = Variant.objects.filter(id__in=ids)
    else:
        variants = Variant.objects.exclude(number__startswith="ошибки_")

    if not variants.exists():
        messages.error(request, "Нет вариантов для экспорта.")
        return redirect("admin_variants")

    buf = export_variants_to_zip(variants)
    filename = f"variants_archive_{datetime.now():%Y-%m-%d_%H-%M}.zip"
    return FileResponse(buf, as_attachment=True, filename=filename, content_type="application/zip")


@admin_required
@require_POST
def variants_archive_import(request):
    """Импортировать варианты из переносимого ZIP-архива."""
    from django.contrib import messages

    from ..services.variant_archive import ArchiveImportError, import_variants_from_zip

    uploaded = request.FILES.get("archive")
    if not uploaded:
        messages.error(request, "Файл не выбран.")
        return redirect("admin_variants")

    try:
        result = import_variants_from_zip(uploaded)
    except ArchiveImportError as e:
        messages.error(request, f"Ошибка архива: {e}")
        return redirect("admin_variants")
    except Exception as e:
        logger.exception("Непредвиденная ошибка при импорте архива вариантов")
        messages.error(request, f"Ошибка импорта: {e}")
        return redirect("admin_variants")

    parts = [f"Импортировано: {result['variants_created']} вар., {result['tasks_created']} зад."]
    if result["renamed"]:
        parts.append("Переименованы: " + "; ".join(result["renamed"]))
    if result["errors"]:
        parts.append("Ошибки: " + "; ".join(result["errors"]))

    messages.success(request, " ".join(parts))
    return redirect("admin_variants")


@admin_required
@require_POST
def variants_bulk_toggle(request):
    """Массовая активация / скрытие вариантов."""
    ids = request.POST.getlist("ids")
    action = request.POST.get("action")
    if ids and action in ("activate", "hide"):
        Variant.objects.filter(id__in=ids).update(is_active=(action == "activate"))
    return _back_to_list(request)


@admin_required
@require_POST
def variants_bulk_delete(request):
    """Массовое удаление вариантов."""
    ids = request.POST.getlist("ids")
    if ids:
        chosen = Variant.objects.filter(id__in=ids).values_list("id", flat=True)
        _with_review_variants(chosen).delete()
    return _back_to_list(request)
