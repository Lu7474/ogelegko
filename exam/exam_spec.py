"""Rules of the exams in one place. They change from year to year: change them here.

The keys are the values of models.ExamType.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ExamSpec:
    duration_minutes: int
    task_count: int
    # primary score -> school grade (ОГЭ, ЕГЭ база)
    grade_table: dict | None = None
    # primary score -> test score (ЕГЭ профиль)
    test_score_table: dict | None = None
    # fewer than required_score points on required_tasks means "2" whatever the total is
    required_tasks: frozenset = frozenset()
    required_score: int = 0
    # from this number on a task is solved on paper: no input field, 2 points
    paper_from: int | None = None
    # from this number on an imported task is checked by the teacher
    teacher_checked_from: int | None = None
    # where the printed variant starts "Часть 2" and stops the answer table.
    # 20 is right for ОГЭ only, the ЕГЭ values are a known issue (CODE_REVIEW.md, 21)
    print_part2_from: int = 20

    def score_to_reach(self, grade: str) -> int | None:
        """Lowest primary score that gives this school grade."""
        table = self.grade_table or {}
        return next((scores.start for scores, value in table.items() if value == grade), None)


# Таблицы перевода баллов (2025/2026)
EXAMS = {
    "oge": ExamSpec(
        duration_minutes=235,  # 3ч 55мин
        task_count=25,
        grade_table={range(0, 8): "2", range(8, 15): "3", range(15, 22): "4", range(22, 33): "5"},
        required_tasks=frozenset(range(15, 20)) | frozenset(range(23, 26)),  # 15–19 и 23–25
        required_score=2,
        paper_from=20,
    ),
    "ege_profile": ExamSpec(
        duration_minutes=235,
        task_count=18,
        test_score_table=dict(
            enumerate(
                [0, 6, 11, 17, 22, 27, 34, 40, 46, 52, 58, 64, 66, 68, 70, 72]
                + [74, 76, 78, 80, 82, 84, 86, 88, 90, 92, 94, 96, 98, 99, 100]
            )
        ),
        teacher_checked_from=13,
    ),
    "ege_base": ExamSpec(
        duration_minutes=180,  # 3ч
        task_count=21,
        grade_table={range(0, 7): "2", range(7, 12): "3", range(12, 17): "4", range(17, 22): "5"},
    ),
}
