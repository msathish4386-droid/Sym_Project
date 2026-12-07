"""
Document ingestion: validate -> store -> extract/chunk -> embed -> index.

Used by the upload page, the REST API and the `ingest_document` management command,
so all three apply the same validation and the same failure handling.
"""
from __future__ import annotations

import hashlib
import logging
import threading

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import close_old_connections, transaction
from django.utils import timezone

from assistant.llm import LLMError, get_llm

from . import processing, vectorstore
from .models import Document, DocumentChunk

logger = logging.getLogger("suchitra")

_MAGIC = {"pdf": b"%PDF", "docx": b"PK\x03\x04"}


class DocumentRejected(Exception):
    """Validation failure; the message is safe to show to the uploader."""


def validate_upload(name: str, data: bytes) -> str:
    file_type = processing.file_type_for(name)
    if file_type not in processing.SUPPORTED_TYPES:
        allowed = ", ".join(sorted(processing.SUPPORTED_TYPES))
        raise DocumentRejected(f"Unsupported file type. Allowed: {allowed}.")
    if not data:
        raise DocumentRejected("The file is empty.")
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise DocumentRejected(f"The file is larger than {settings.MAX_UPLOAD_MB} MB.")
    magic = _MAGIC.get(file_type)
    if magic and not data.startswith(magic):
        raise DocumentRejected("The file's contents do not match its extension.")
    if file_type in {"txt", "md"} and b"\x00" in data[:4096]:
        raise DocumentRejected("The text file appears to be binary.")
    return file_type


def create_document(*, name: str, data: bytes, title: str = "", visibility: str = Document.Visibility.ALL,
                    uploaded_by=None) -> Document:
    file_type = validate_upload(name, data)
    digest = hashlib.sha256(data).hexdigest()
    existing = Document.objects.filter(sha256=digest).first()
    if existing:
        raise DocumentRejected(f"This file has already been uploaded as “{existing.title}”.")
    document = Document(
        title=(title or name.rsplit(".", 1)[0]).strip()[:255],
        original_name=name[:255],
        file_type=file_type,
        file_size=len(data),
        sha256=digest,
        visibility=visibility,
        uploaded_by=uploaded_by,
    )
    document.file.save(name, ContentFile(data), save=False)
    document.save()
    return document


def schedule_processing(document: Document) -> None:
    """Process in a background thread (web requests) or inline (tests, CLI)."""
    if not settings.DOCUMENT_PROCESSING_ASYNC:
        process_document(document.pk)
        return

    def run() -> None:
        try:
            process_document(document.pk)
        finally:
            close_old_connections()

    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True, name=f"ingest-{document.pk}").start())


def process_document(document_id: int) -> Document:
    document = Document.objects.get(pk=document_id)
    document.status = Document.Status.PROCESSING
    document.error_message = ""
    document.save(update_fields=["status", "error_message", "updated_at"])
    store = None
    try:
        llm = get_llm()
        store = vectorstore.get_vector_store()
        with document.file.open("rb") as handle:
            data = handle.read()
        result, chunk_data = processing.build_chunks(data, document.file_type, document.title)
        with transaction.atomic():
            document.chunks.all().delete()
            store.delete_document(document.pk)
            chunks = DocumentChunk.objects.bulk_create(
                DocumentChunk(document=document, index=i, **vars(c)) for i, c in enumerate(chunk_data)
            )
            embeddings = llm.embed([c.embedding_text for c in chunks])
            store.upsert([c.vector_id for c in chunks], embeddings, document.pk)
    except (processing.ExtractionError, LLMError) as exc:
        return _fail(document, str(exc), store)
    except Exception:  # noqa: BLE001 - never leave a document stuck in "processing"
        logger.exception("Unexpected error processing document %s", document.pk)
        return _fail(document, "Unexpected error while processing the document.", store)

    document.status = Document.Status.READY
    document.page_count = result.page_count
    document.chunk_count = len(chunks)
    document.used_ocr = result.used_ocr
    document.embedding_model = llm.embedding_signature
    document.processed_at = timezone.now()
    document.save()
    logger.info("Indexed document %s: %s chunks", document.pk, len(chunks))
    return document


def embed_existing_chunks(document: Document, store, llm, using: str = "default", batch: int = 64) -> int:
    """(Re)build a document's vectors from its existing chunks, without re-chunking.

    Chunk ids stay the same, so citations saved in old chat messages remain valid.
    """
    chunks = list(DocumentChunk.objects.using(using).filter(document_id=document.pk).order_by("index"))
    store.delete_document(document.pk)
    for start in range(0, len(chunks), batch):
        part = chunks[start : start + batch]
        store.upsert([c.vector_id for c in part], llm.embed([c.embedding_text for c in part]), document.pk)
    Document.objects.using(using).filter(pk=document.pk).update(embedding_model=llm.embedding_signature)
    return len(chunks)


def _fail(document: Document, message: str, store) -> Document:
    try:
        if store is not None:
            store.delete_document(document.pk)  # drop any vectors written before the failure
    except Exception:  # noqa: BLE001
        logger.exception("Could not clean vectors for failed document %s", document.pk)
    document.status = Document.Status.FAILED
    document.error_message = message[:500]
    document.chunk_count = 0
    document.save(update_fields=["status", "error_message", "chunk_count", "updated_at"])
    logger.warning("Document %s failed: %s", document.pk, message)
    return document
