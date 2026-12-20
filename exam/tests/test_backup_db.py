"""The copy of the database that the deploy makes before "migrate"."""

import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase

from ..management.commands import backup_db
from ..models import ExamType, SchoolClass

POSTGRES = connection.vendor == "postgresql"


class BackupTests(TransactionTestCase):
    """No wrapping transaction: the copy is made by another connection."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def backup(self):
        call_command("backup_db", dir=str(self.folder), stdout=StringIO())

    def files(self):
        return sorted(p.name for p in self.folder.iterdir())

    @unittest.skipIf(POSTGRES, "SQLite only")
    def test_sqlite_copy_has_the_data(self):
        SchoolClass.objects.create(name="9А", exam_type=ExamType.OGE)

        self.backup()

        [name] = self.files()
        copy = sqlite3.connect(self.folder / name)
        self.addCleanup(copy.close)
        self.assertEqual(copy.execute("SELECT name FROM exam_schoolclass").fetchall(), [("9А",)])

    @unittest.skipUnless(POSTGRES and shutil.which("pg_dump"), "PostgreSQL with pg_dump only")
    def test_postgres_copy_has_the_tables(self):
        self.backup()

        [name] = self.files()
        listing = subprocess.run(
            ["pg_restore", "--list", str(self.folder / name)], capture_output=True, text=True, check=True
        )
        self.assertIn("TABLE DATA public exam_schoolclass", listing.stdout)

    def test_only_the_last_copies_are_kept(self):
        suffix = ".dump" if POSTGRES else ".sqlite3"
        for day in range(1, 13):
            (self.folder / f"2000-01-{day:02}_00-00-00{suffix}").write_bytes(b"old")

        method = "_dump_postgres" if POSTGRES else "_dump_sqlite"
        with patch.object(backup_db.Command, method):
            self.backup()

        self.assertEqual(len(self.files()), backup_db.KEEP)
        self.assertEqual(self.files()[0], f"2000-01-04_00-00-00{suffix}")

    def test_failed_dump_leaves_nothing(self):
        method = "_dump_postgres" if POSTGRES else "_dump_sqlite"
        with patch.object(backup_db.Command, method, side_effect=CommandError("boom")):
            with self.assertRaises(CommandError):
                self.backup()

        self.assertEqual(self.files(), [])

    def test_password_is_not_on_the_command_line(self):
        settings_dict = {"NAME": "egedb", "USER": "egeuser", "PASSWORD": "s3cret", "HOST": "h", "PORT": 5432}
        done = subprocess.CompletedProcess([], 0, "", "")
        with (
            patch.object(backup_db, "connection") as fake,
            patch.object(backup_db.subprocess, "run", return_value=done) as run,
        ):
            fake.vendor, fake.settings_dict = "postgresql", settings_dict
            self.backup()

        command = run.call_args.args[0]
        self.assertNotIn("s3cret", " ".join(command))
        self.assertEqual(run.call_args.kwargs["env"]["PGPASSWORD"], "s3cret")
        self.assertEqual(command[-1], "egedb")

    def test_pg_dump_error_stops_the_deploy(self):
        failed = subprocess.CompletedProcess([], 1, "", "no such database")
        with (
            patch.object(backup_db, "connection") as fake,
            patch.object(backup_db.subprocess, "run", return_value=failed),
        ):
            fake.vendor, fake.settings_dict = "postgresql", {"NAME": "egedb"}
            with self.assertRaisesMessage(CommandError, "no such database"):
                self.backup()

        self.assertEqual(self.files(), [])
