"""
Put uploaded document files back into MEDIA_ROOT from the copies bundled in data/.

On hosts without a persistent disk (e.g. Render's free plan) MEDIA_ROOT is empty after
every restart. Answers don't need the files (text and vectors are in the database), but
"Re-index" does. Files are matched by SHA-256, so only identical files are restored.

    python manage.py restore_documents
"""
import hashlib

from django.conf import settings
from django.core.management.base import BaseCommand

from documents.models import Document


class Command(BaseCommand):
    help = "Restore missing document files from the bundled data/ folder (matched by SHA-256)."

    def handle(self, *args, **options):
        bundled = {}
        for path in (settings.BASE_DIR / "data").glob("*"):
            if path.is_file():
                bundled[hashlib.sha256(path.read_bytes()).hexdigest()] = path

        restored = missing = 0
        for document in Document.objects.all():
            if document.file and document.file.storage.exists(document.file.name):
                continue
            source = bundled.get(document.sha256)
            if source is None:
                missing += 1
                continue
            target = settings.MEDIA_ROOT / document.file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
            restored += 1
        self.stdout.write(f"Document files restored: {restored}; not available to restore: {missing}")
