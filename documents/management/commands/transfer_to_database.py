"""
Copy ALL application data from the current database (normally db.sqlite3) into another
database (normally a hosted PostgreSQL), including the search vectors.

    # in .env:  TRANSFER_TARGET_DATABASE_URL=postgresql://user:pass@host/db?sslmode=require
    python manage.py transfer_to_database

The source database is only READ - it is left exactly as it was, as your backup.
The target must be empty: the command refuses to run if it already has users.
"""
import io
import json
import re
import tempfile
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import OperationalError, connections

from assistant.llm import LLMError, get_llm
from documents.models import Document
from documents.services import embed_existing_chunks
from documents.vectorstore import DatabaseVectorStore

APPS = ["accounts", "documents", "assistant", "support"]
# Recreated by `migrate` on the target, or not worth moving.
EXCLUDE = ["contenttypes", "auth.permission", "sessions", "documents.vectorentry"]


def sanitize_for_postgres(value, _count=None):
    """Remove NUL bytes from every string (PostgreSQL text can't hold them).

    In this booklet they are bullet glyphs extracted as a lone NUL line, so "\\n\\x00\\n"
    becomes "\\n- " to keep the list readable, matching what processing.py now produces.
    Returns (cleaned value, number of strings changed).
    """
    count = [0] if _count is None else _count
    if isinstance(value, str):
        if "\x00" in value:
            count[0] += 1
            value = re.sub(r"(^|\n)\x00(\n|$)", r"\1- ", value).replace("\x00", "")
    elif isinstance(value, list):
        value = [sanitize_for_postgres(v, count)[0] for v in value]
    elif isinstance(value, dict):
        value = {k: sanitize_for_postgres(v, count)[0] for k, v in value.items()}
    return value, count[0]


class Command(BaseCommand):
    help = "Copy all data (and search vectors) from this database into TRANSFER_TARGET_DATABASE_URL."

    def handle(self, *args, **options):
        if "target" not in settings.DATABASES:
            raise CommandError("Set TRANSFER_TARGET_DATABASE_URL in .env to the database to copy INTO.")
        source, target = settings.DATABASES["default"], settings.DATABASES["target"]
        if (source["ENGINE"], source["NAME"], source.get("HOST")) == (target["ENGINE"], target["NAME"], target.get("HOST")):
            raise CommandError("The target is the same database as the source.")
        self.stdout.write(f"From: {source['ENGINE'].rsplit('.', 1)[-1]} {Path(str(source['NAME'])).name}")
        self.stdout.write(f"To:   {target['ENGINE'].rsplit('.', 1)[-1]} {target['NAME']} on {target.get('HOST') or 'local'}")

        placeholders = {"USER", "PASSWORD", "user", "pass"}
        if target.get("USER") in placeholders or target.get("PASSWORD") in placeholders or "xxxx" in str(target.get("HOST")):
            raise CommandError("TRANSFER_TARGET_DATABASE_URL still contains the example values (USER / PASSWORD / "
                               "ep-xxxx). Copy your real connection string from the Neon dashboard (Connect).")
        try:
            connections["target"].ensure_connection()
        except OperationalError as exc:
            detail = str(exc).splitlines()[0]
            raise CommandError(f"Could not connect to the target database: {detail}\n"
                               "Check the user name, password and host in TRANSFER_TARGET_DATABASE_URL.") from exc

        try:
            llm = get_llm()  # fail early if the embedding model can't load
        except LLMError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write("1/5 Creating tables in the target…")
        call_command("migrate", database="target", interactive=False, verbosity=0)

        user_model = apps.get_model(settings.AUTH_USER_MODEL)
        if user_model.objects.using("target").exists():
            raise CommandError("The target database already contains users. Refusing to overwrite it; "
                               "use a new, empty database.")

        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "data.json"
            self.stdout.write("2/5 Reading all data from the source (read-only)…")
            # Export to memory and write UTF-8 ourselves: dumpdata's own file output uses the
            # Windows code page and fails on characters such as "‑" in chat answers.
            buffer = io.StringIO()
            call_command("dumpdata", natural_foreign=True, exclude=EXCLUDE, indent=None,
                         stdout=buffer, database="default", verbosity=0)
            records, fixed = sanitize_for_postgres(json.loads(buffer.getvalue()))
            if fixed:
                self.stdout.write(f"    cleaned {fixed} text value(s) containing NUL bytes (PostgreSQL rejects them)")
            dump.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            self.stdout.write("3/5 Writing it into the target…")
            call_command("loaddata", str(dump), database="target", verbosity=0)

        self.stdout.write("4/5 Resetting id counters in the target…")
        self._reset_sequences()

        self.stdout.write("5/5 Building search vectors in the target…")
        store = DatabaseVectorStore(llm.embedding_signature, using="target")
        vectors = 0
        for document in Document.objects.using("target").filter(status=Document.Status.READY):
            vectors += embed_existing_chunks(document, store, llm, using="target")

        self._verify(vectors)

    def _reset_sequences(self):
        """After rows are inserted with explicit ids, PostgreSQL's counters must be moved past them,
        or the next new user/chat/ticket would collide. (A no-op on SQLite.)"""
        connection = connections["target"]
        models = [m for label in ["auth", *APPS] for m in apps.get_app_config(label).get_models()]
        statements = connection.ops.sequence_reset_sql(no_style(), models)
        if statements:
            with connection.cursor() as cursor:
                for sql in statements:
                    cursor.execute(sql)

    def _verify(self, vectors: int):
        self.stdout.write("\nRows copied (source → target):")
        ok = True
        for label in APPS:
            for model in apps.get_app_config(label).get_models():
                if model._meta.label_lower in EXCLUDE:
                    continue
                a, b = model.objects.using("default").count(), model.objects.using("target").count()
                ok &= a == b
                mark = self.style.SUCCESS("ok") if a == b else self.style.ERROR("MISMATCH")
                self.stdout.write(f"  {model._meta.label:<28} {a:>6} → {b:<6} {mark}")
        self.stdout.write(f"  {'search vectors':<28} {'':>6}   {vectors:<6}")
        if not ok:
            raise CommandError("Some tables did not copy completely; see above. The source is unchanged.")
        self.stdout.write(self.style.SUCCESS(
            "\nDone. Your source database was only read and is unchanged.\n"
            "To use the new database: set DATABASE_URL to it and VECTOR_STORE_BACKEND=database."
        ))
