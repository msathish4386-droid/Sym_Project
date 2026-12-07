"""
Index a document from disk (synchronously).

    python manage.py ingest_document "data/Suchitra Academy Policies (REVISED).pdf"
    python manage.py ingest_document file.pdf --title "Policies" --visibility admins
    python manage.py ingest_document file.pdf --replace     # re-index an already-uploaded file
"""
import hashlib
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from documents import services
from documents.models import Document


class Command(BaseCommand):
    help = "Upload and index a policy document from a local path."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--title", default="")
        parser.add_argument("--visibility", choices=Document.Visibility.values, default=Document.Visibility.ALL)
        parser.add_argument("--replace", action="store_true", help="Re-index if this exact file is already uploaded.")

    def handle(self, *args, **options):
        path = Path(options["path"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        data = path.read_bytes()

        existing = Document.objects.filter(sha256=hashlib.sha256(data).hexdigest()).first()
        if existing and options["replace"]:
            document = existing
            self.stdout.write(f"Re-indexing existing document #{document.pk} “{document.title}”…")
        else:
            try:
                document = services.create_document(
                    name=path.name, data=data, title=options["title"] or path.stem, visibility=options["visibility"]
                )
            except services.DocumentRejected as exc:
                hint = " Use --replace to re-index it." if existing else ""
                raise CommandError(f"{exc}{hint}") from exc
            self.stdout.write(f"Created document #{document.pk} “{document.title}”. Indexing…")

        document = services.process_document(document.pk)
        if document.status != Document.Status.READY:
            raise CommandError(f"Indexing failed: {document.error_message}")
        self.stdout.write(self.style.SUCCESS(
            f"Indexed {document.page_count} pages into {document.chunk_count} chunks."
        ))
