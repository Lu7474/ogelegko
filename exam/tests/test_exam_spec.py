"""The rules of an exam are written once: everything else must follow them."""

from dataclasses import replace
from unittest.mock import patch

from django.test import SimpleTestCase

from ..exam_spec import EXAMS
from ..models import ExamType
from ..utils import get_grade
from ..views.student import _grade_phrase


class ExamSpecTests(SimpleTestCase):
    def test_every_exam_type_has_rules(self):
        self.assertEqual(set(EXAMS), set(ExamType.values))

    def test_grade_table_has_no_gaps(self):
        for name, spec in EXAMS.items():
            if not spec.grade_table:
                continue
            ranges = sorted(spec.grade_table, key=lambda r: r.start)
            self.assertEqual(ranges[0].start, 0, name)
            for low, high in zip(ranges, ranges[1:]):
                self.assertEqual(low.stop, high.start, name)

    def test_grade_and_phrase_follow_a_changed_threshold(self):
        stricter = replace(
            EXAMS["oge"],
            grade_table={range(0, 8): "2", range(8, 16): "3", range(16, 22): "4", range(22, 33): "5"},
        )
        with patch.dict(EXAMS, {"oge": stricter}):
            self.assertEqual(get_grade("oge", 15), "3")
            self.assertIn("ещё 1 балл.", _grade_phrase("oge", "3", 15))
            self.assertEqual(EXAMS["oge"].score_to_reach("4"), 16)

    def test_nothing_to_reach_above_the_top_grade(self):
        self.assertIsNone(EXAMS["oge"].score_to_reach("6"))
        self.assertIsNone(EXAMS["ege_profile"].score_to_reach("4"))
