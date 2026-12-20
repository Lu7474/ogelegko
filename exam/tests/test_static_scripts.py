"""Scripts are served by the site itself or pinned: a new release must not change the site on its own."""

import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


class ScriptSourcesTests(SimpleTestCase):
    def templates(self):
        for path in Path(settings.BASE_DIR, "templates").rglob("*.html"):
            yield path.name, path.read_text(encoding="utf-8")

    def test_outside_scripts_have_a_version_and_a_hash(self):
        for name, text in self.templates():
            for tag in re.findall(r"<(?:script|link)\b[^>]*cdn\.jsdelivr\.net[^>]*>", text):
                self.assertRegex(tag, r"@\d+\.\d+\.\d+/", name)
                self.assertIn('integrity="sha384-', tag, name)

    def test_local_vendor_files_exist(self):
        used = {p for _, text in self.templates() for p in re.findall(r"'(vendor/[^']+)'", text)}

        self.assertEqual(len(used), 2)
        for path in used:
            self.assertIsNotNone(finders.find(path), path)
