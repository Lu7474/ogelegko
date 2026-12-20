"""Parsing of СдамГИА pages.

The pages below are small hand-written copies of the markup the parser looks for.
They check our logic, not that the site still has this markup.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from ..parsers.sdamgia import ParserError, SdamgiaParser

BASE = "https://math-oge.sdamgia.ru"


def variant_page(*tasks):
    spans = "".join(
        f'<span class="prob_nums">Тип {kind} № <a href="/problem?id={pid}">{pid}</a></span>'
        for kind, pid in tasks
    )
    return f"<html><body>{spans}</body></html>"


def block(pid, *bodies):
    inner = "".join(f'<div class="pbody">{body}</div>' for body in bodies)
    return f'<div class="prob_maindiv"><a href="/problem?id={pid}">{pid}</a>{inner}</div>'


class ParserTestCase(SimpleTestCase):
    def setUp(self):
        self.parser = SdamgiaParser()

    def serve(self, html):
        return patch.object(self.parser, "_get", return_value=SimpleNamespace(text=html))

    def parse(self, html, pid="1"):
        with self.serve(html):
            return self.parser._parse_problem(pid, BASE, task_number="6")


class VariantPageTests(ParserTestCase):
    def numbers(self, html):
        with self.serve(html):
            return self.parser._get_problem_ids_from_variant(BASE + "/test?id=1")

    def test_repeated_type_gets_sub_numbers(self):
        page = variant_page((1, 10), (19, 11), (19, 12), (20, 13))

        self.assertEqual(self.numbers(page), [("1", "10"), ("19.1", "11"), ("19.2", "12"), ("20", "13")])

    def test_the_same_problem_is_taken_once(self):
        self.assertEqual(self.numbers(variant_page((1, 10), (2, 10))), [("1", "10")])

    def test_page_without_types_is_numbered_in_order(self):
        page = block(5, "a") + block(7, "b")

        self.assertEqual(self.numbers(page), [("1", "5"), ("2", "7")])

    def test_address_without_id_is_refused(self):
        with self.assertRaises(ParserError):
            self.parser.parse_variant(BASE + "/test")


class ProblemPageTests(ParserTestCase):
    def test_condition_and_answer(self):
        task = self.parse(block(1, "Найдите x.", "Решение. Очевидно.") + "")

        self.assertEqual(task["text"], "Найдите x.")
        self.assertEqual(task["source_id"], "1")

    def test_pictures_get_full_addresses(self):
        task = self.parse(block(1, 'График: <img src="/get_file?id=5">'))

        self.assertIn(f'src="{BASE}/get_file?id=5"', task["text"])

    def test_common_condition_of_a_group_is_folded(self):
        page = block(1, "Участок земли.", "Найдите площадь дома.") + block(2, "Найдите длину забора.")

        task = self.parse(page)

        self.assertIn('<div class="shared-context-body">Участок земли.</div>', task["text"])
        self.assertTrue(task["text"].endswith("<br>Найдите площадь дома."))

    def test_page_without_the_block_is_an_error(self):
        with self.assertRaises(ParserError):
            self.parse("<html><body>ничего</body></html>")


class AnswerTests(ParserTestCase):
    def answer(self, extra):
        return self.parse(f'<div class="prob_maindiv"><a href="/problem?id=1">1</a>{extra}</div>')[
            "correct_answer"
        ]

    def test_answer_after_the_word(self):
        self.assertEqual(self.answer("<p><span>Ответ: 0,4</span></p>"), "0,4")

    def test_answer_in_a_sibling_tag(self):
        self.assertEqual(self.answer("<p><span>Ответ:</span> <b>12</b></p>"), "12")

    def test_answer_in_the_next_table_cell(self):
        self.assertEqual(self.answer("<table><tr><td>Ответ:</td><td>7</td></tr></table>"), "7")

    def test_unit_and_tail_are_dropped(self):
        self.assertEqual(self.answer("<p>Ответ: 25 км. Аналоги к заданию № 1</p>"), "25")

    def test_minus_sign_becomes_a_hyphen(self):
        self.assertEqual(self.answer("<p>Ответ: \u22123</p>"), "-3")

    def test_criteria_when_there_is_no_answer(self):
        criteria = '<div class="pbody">Критерии оценивания выполнения задания</div>'

        self.assertTrue(self.answer(criteria).startswith("Критерии"))

    def test_nothing_found(self):
        self.assertEqual(self.answer('<div class="pbody">Докажите.</div>'), "")
