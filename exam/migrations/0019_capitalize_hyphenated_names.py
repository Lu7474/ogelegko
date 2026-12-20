"""Names with a hyphen were saved as "Петров-водкин"; login now expects "Петров-Водкин"."""

from django.db import migrations


def capitalize_hyphenated(apps, schema_editor):
    Student = apps.get_model("exam", "Student")
    for student in Student.objects.filter(full_name__contains="-"):
        words = student.full_name.split()
        name = " ".join("-".join(part.capitalize() for part in word.split("-")) for word in words)
        taken = Student.objects.filter(school_class_id=student.school_class_id, full_name=name)
        if name != student.full_name and not taken.exists():
            student.full_name = name
            student.save(update_fields=["full_name"])


class Migration(migrations.Migration):
    dependencies = [("exam", "0018_attempt_exam_attemp_student_02c4de_idx")]

    operations = [migrations.RunPython(capitalize_hyphenated, migrations.RunPython.noop)]
