import re
from fractions import Fraction

from .exam_spec import EXAMS
from .models import REVIEW_VARIANT_PREFIX


def normalize_full_name(name: str) -> str:
    """Trim, collapse whitespace, title-case each word.

    "иванов   иван иванович" → "Иванов Иван Иванович"
    "ПЕТРОВ ПЁТР"            → "Петров Пётр"
    """
    return " ".join("-".join(part.capitalize() for part in word.split("-")) for word in name.split())


def normalize_answer(answer: str) -> str:
    """Нормализует ответ для сравнения. Приводит дроби и числа к единому формату."""
    answer = answer.strip()
    # Нормализуем знаки минуса: U+2212 (математический), U+2013 (en-dash) → ASCII дефис
    answer = answer.replace("\u2212", "-").replace("\u2013", "-")
    # Нормализуем π: "pi" после цифры ("27pi") или отдельно ("pi") → символ π
    answer = re.sub(r"(?i)(?<=\d)pi|^pi$", "π", answer)
    answer = answer.replace(",", ".").replace(" ", "")
    # Убираем π из конца числового ответа: "27π" → "27", "-3π" → "-3"
    # (ученик вводит только коэффициент, π — часть единицы измерения ответа)
    answer = re.sub(r"^(-?\d+(?:\.\d+)?)π$", r"\1", answer)
    if not answer:
        return ""

    # Попробуем распарсить как дробь (1/2, 3/4)
    if "/" in answer:
        try:
            frac = Fraction(answer)
            return str(float(frac))
        except (ValueError, ZeroDivisionError, OverflowError):
            pass

    # Попробуем как число
    try:
        num = float(answer)
        # Если целое — убираем .0
        if num == int(num):
            return str(int(num))
        return str(num)
    except (ValueError, OverflowError):
        # OverflowError: "inf", "1e999" or a number too long for float
        pass

    # Иначе возвращаем как есть (в нижнем регистре)
    return answer.lower()


def check_answer(student_answer: str, correct_answer: str) -> bool:
    """Проверяет правильность ответа с нормализацией.
    Правильный ответ может содержать несколько вариантов через | (например, 234|243|324).
    Если правильный ответ вида Nπ — принимается и ответ без π (ученик не может набрать символ).
    """
    if not student_answer or not student_answer.strip():
        return False
    norm_student = normalize_answer(student_answer)
    alternatives = [normalize_answer(a) for a in correct_answer.split("|")]
    if norm_student in alternatives:
        return True
    # Для ответов вида "Nπ": принимаем коэффициент без π
    # "27π" → принять "27" или "27pi"; "π" (без коэффициента) — не упрощаем
    for alt in alternatives:
        if alt.endswith("π") and len(alt) > 1:
            coeff = normalize_answer(alt[:-1])
            if coeff and norm_student == coeff:
                return True
    return False


def get_grade(exam_type: str, primary_score: int) -> str:
    """Возвращает оценку/тестовый балл по первичному баллу."""
    spec = EXAMS.get(exam_type)
    if not spec:
        return "—"

    if spec.test_score_table:
        if primary_score in spec.test_score_table:
            return str(spec.test_score_table[primary_score])
        # Если больше максимума в таблице
        return "100" if primary_score >= max(spec.test_score_table) else "0"

    for score_range, grade in spec.grade_table.items():
        if primary_score in score_range:
            return grade
    return "5"


def compute_task_stats(answers_qs) -> dict:
    """Подсчитывает статистику по номерам заданий из переданного queryset ответов.

    Returns: {task_number: {"tried": int, "correct": int}}
    """
    stats: dict = {}
    answers_qs = answers_qs.exclude(attempt__variant__number__startswith=REVIEW_VARIANT_PREFIX)
    # an answer still waiting for the teacher is neither right nor wrong yet
    answers_qs = answers_qs.exclude(is_correct__isnull=True)
    for answer in answers_qs.select_related("task").exclude(task__isnull=True):
        num = answer.task.number
        if num not in stats:
            stats[num] = {"tried": 0, "correct": 0}
        stats[num]["tried"] += 1
        if answer.is_correct is True:
            stats[num]["correct"] += 1
    return stats


def get_grade_display(exam_type: str, grade: str) -> str:
    """Форматирует отображение оценки."""
    spec = EXAMS.get(exam_type)
    if spec and spec.test_score_table:
        return f"{grade} тестовых баллов"
    return f"Оценка: {grade}"


def get_grade_for_attempt(attempt) -> str:
    """Вычисляет оценку с учётом обязательного минимума (есть только у ОГЭ).

    Если по обязательным заданиям набрано меньше минимума — оценка 2
    независимо от общего первичного балла.
    """
    if attempt.is_review:
        # a few repeated tasks cannot be graded on the full exam scale
        return ""

    exam_type = attempt.variant.exam_type

    spec = EXAMS.get(exam_type)

    if spec and spec.required_tasks:
        section_score = 0
        for answer in attempt.answers.select_related("task").all():
            try:
                n = int(str(answer.task.number).split(".")[0])
            except (ValueError, TypeError):
                continue
            if n in spec.required_tasks:
                if answer.awarded_points is not None:
                    section_score += answer.awarded_points
                elif answer.is_correct:
                    section_score += answer.task.points
        if section_score < spec.required_score:
            return "2"

    return get_grade(exam_type, attempt.score)
