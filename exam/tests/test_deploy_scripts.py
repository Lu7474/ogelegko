"""The shell scripts that run on the server, tried out in a temporary directory."""

import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


def _bash():
    """Git Bash on Windows: the "bash" of System32 starts WSL, which may be absent."""
    git = shutil.which("git")
    if git:
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").exists():
                return str(folder / "bin" / "bash.exe")
    return shutil.which("bash")


BASH = _bash()


@unittest.skipUnless(BASH, "no bash here")
class RemoveStaleFilesTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, *names, text="x"):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")

    def listing(self, name, *files):
        self.put(name, text="".join(f"{f}\n" for f in files))

    def run_script(self):
        script = Path(settings.BASE_DIR, "deploy", "remove_stale.sh").as_posix()
        return subprocess.run([BASH, script], cwd=self.root, capture_output=True, encoding="utf-8")

    def test_removes_what_is_no_longer_in_the_repository(self):
        self.put("manage.py", "exam/old.py", "exam/Описание.md", "own notes.txt", "exam/kept.py")
        self.listing(".deployed_files", "manage.py", "exam/old.py", "exam/Описание.md", "exam/kept.py")
        self.listing("deploy_manifest.txt", "manage.py", "exam/kept.py")

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "exam/old.py").exists())
        self.assertFalse((self.root / "exam/Описание.md").exists())
        self.assertTrue((self.root / "exam/kept.py").exists())
        # a file that no deploy brought is not ours to delete
        self.assertTrue((self.root / "own notes.txt").exists())
        self.assertEqual(
            (self.root / ".deployed_files").read_text(encoding="utf-8"), "manage.py\nexam/kept.py\n"
        )

    def test_server_data_survives_even_if_it_was_once_committed(self):
        precious = [".env", "db.sqlite3", "logs/app.log", "media/tasks/a.png", "venv/bin/python"]
        self.put("manage.py", *precious)
        self.listing(".deployed_files", "manage.py", *precious)
        self.listing("deploy_manifest.txt", "manage.py")

        self.run_script()

        for name in precious:
            self.assertTrue((self.root / name).exists(), name)

    def test_first_deploy_only_remembers_the_files(self):
        self.put("manage.py", "exam/old.py")
        self.listing("deploy_manifest.txt", "manage.py")

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "exam/old.py").exists())
        self.assertTrue((self.root / ".deployed_files").exists())

    def test_broken_list_removes_nothing(self):
        self.put("manage.py", "exam/a.py")
        self.listing(".deployed_files", "manage.py", "exam/a.py")
        self.put("deploy_manifest.txt", text="")

        result = self.run_script()

        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.root / "exam/a.py").exists())


class _Answer(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):
        self.send_response(self.status)
        self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipUnless(BASH and shutil.which("curl"), "no bash or curl here")
class CheckSiteTests(SimpleTestCase):
    def check(self, status):
        handler = type("Handler", (_Answer,), {"status": status})
        server = HTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        script = Path(settings.BASE_DIR, "deploy", "check_site.sh").as_posix()
        url = f"http://127.0.0.1:{server.server_port}/"
        return subprocess.run([BASH, script, url, "2", "0"], capture_output=True, encoding="utf-8")

    def test_working_site(self):
        self.assertEqual(self.check(200).returncode, 0)

    def test_broken_site(self):
        result = self.check(502)

        self.assertEqual(result.returncode, 1)
        self.assertIn("answered 502", result.stdout)
