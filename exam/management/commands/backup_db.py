"""Saves a copy of the database: the deploy runs it before "migrate"."""

import os
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

KEEP = 10


class Command(BaseCommand):
    help = "Копия базы данных (PostgreSQL через pg_dump или SQLite)"

    def add_arguments(self, parser):
        # outside the project: nothing there can be served by the web server
        default = os.environ.get("BACKUP_DIR") or str(Path.home() / "ege-backups")
        parser.add_argument("--dir", default=default)

    def handle(self, *args, **options):
        folder = Path(options["dir"])
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)  # names, password hashes and answers of pupils

        postgres = connection.vendor == "postgresql"
        suffix = ".dump" if postgres else ".sqlite3"
        target = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}{suffix}"
        part = folder / f"{target.name}.part"
        try:
            part.touch(mode=0o600)
            (self._dump_postgres if postgres else self._dump_sqlite)(part)
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)  # a failed dump must not pass for a copy

        for old in sorted(folder.glob(f"*{suffix}"))[:-KEEP]:
            old.unlink()
        self.stdout.write(f"Копия базы: {target}")

    def _dump_postgres(self, target):
        db = connection.settings_dict
        command = ["pg_dump", "--format=custom", f"--file={target}"]
        for flag, key in (("--host", "HOST"), ("--port", "PORT"), ("--username", "USER")):
            if db.get(key):
                command.append(f"{flag}={db[key]}")
        command.append(db["NAME"])
        # the password goes through the environment: arguments are visible to every user
        env = {**os.environ, "PGPASSWORD": db.get("PASSWORD") or ""}
        try:
            result = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace")
        except FileNotFoundError:
            raise CommandError("pg_dump не найден: установите клиент PostgreSQL")
        if result.returncode:
            raise CommandError(f"pg_dump завершился с ошибкой: {result.stderr.strip()}")

    def _dump_sqlite(self, target):
        connection.ensure_connection()
        copy = sqlite3.connect(target)
        try:
            connection.connection.backup(copy)
        finally:
            copy.close()
