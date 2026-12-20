"""Every package the server installs is pinned, so a deploy cannot bring a surprise version."""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class PinnedRequirementsTests(SimpleTestCase):
    def lines(self):
        text = Path(settings.BASE_DIR, "requirements.txt").read_text(encoding="utf-8")
        return [line for line in text.splitlines() if line and not line.lstrip().startswith("#")]

    def test_everything_is_pinned(self):
        for line in self.lines():
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[\w.]+(; .+)?$")

    def test_soupsieve_is_given_for_both_pythons(self):
        # pip-compile keeps only one of the two lines: see requirements.in
        markers = [re.split("; ", line)[-1] for line in self.lines() if line.startswith("soupsieve==")]

        self.assertEqual(markers, ['python_version < "3.12"', 'python_version >= "3.12"'])
