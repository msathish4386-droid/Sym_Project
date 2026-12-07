import logging
import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

logger = logging.getLogger("suchitra")


def document_upload_path(instance: "Document", filename: str) -> str:
    """Store files under a random name; the original name is kept only in the database."""
    return f"documents/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class Document(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    class Visibility(models.TextChoices):
        ALL = "all", "All signed-in users"
        ADMINS = "admins", "Administrators only"

    title = models.CharField(max_length=255)
    file = models.FileField(upload_to=document_upload_path)
    original_name = models.CharField(max_length=255)
    file_type = models.CharField(max_length=10)
    file_size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    error_message = models.CharField(max_length=500, blank=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    used_ocr = models.BooleanField(default=False)
    # Which embedding model built this document's vectors; a mismatch means it must be re-indexed.
    embedding_model = models.CharField(max_length=100, blank=True)
    visibility = models.CharField(max_length=10, choices=Visibility.choices, default=Visibility.ALL, db_index=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.title

    @staticmethod
    def allowed_visibilities(user) -> list[str]:
        """Which documents a user may receive answers from."""
        if getattr(user, "is_admin_role", False):
            return [Document.Visibility.ALL, Document.Visibility.ADMINS]
        return [Document.Visibility.ALL]


class DocumentChunk(models.Model):
    """One retrievable passage. The text lives here; the vector store only holds the embedding."""

    class Status(models.TextChoices):
        ADOPTED = "adopted", "Adopted policy"
        SUGGESTED = "suggested", "Suggested addition"
        DRAFT = "draft", "Not yet approved"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    index = models.PositiveIntegerField()
    text = models.TextField()
    policy_title = models.CharField(max_length=255, blank=True)
    policy_number = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=150, blank=True)
    section = models.CharField(max_length=255, blank=True)
    page_start = models.PositiveIntegerField(null=True, blank=True)
    page_end = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ADOPTED)

    class Meta:
        ordering = ["document", "index"]
        constraints = [models.UniqueConstraint(fields=["document", "index"], name="unique_chunk_index")]

    def __str__(self) -> str:
        return f"{self.document} #{self.index}"

    @property
    def vector_id(self) -> str:
        return f"chunk-{self.pk}"

    @staticmethod
    def pk_from_vector_id(vector_id: str) -> int | None:
        prefix, _, value = vector_id.partition("-")
        return int(value) if prefix == "chunk" and value.isdigit() else None

    @property
    def pages_label(self) -> str:
        if self.page_start is None:
            return ""
        if self.page_end and self.page_end != self.page_start:
            return f"pp. {self.page_start}–{self.page_end}"
        return f"p. {self.page_start}"

    @property
    def embedding_text(self) -> str:
        """Text sent to the embedding model: headings give the vector useful context."""
        return "\n".join(part for part in (self.policy_title, self.section, self.text) if part)

    def citation(self, score: float | None = None, excerpt_chars: int = 320) -> dict:
        excerpt = self.text if len(self.text) <= excerpt_chars else self.text[:excerpt_chars].rsplit(" ", 1)[0] + "…"
        return {
            "chunk_id": self.pk,
            "document": self.document.title,
            "policy_title": self.policy_title,
            "policy_number": self.policy_number,
            "section": self.section,
            "pages": self.pages_label,
            "status": self.status,
            "excerpt": excerpt,
            "score": round(score, 3) if score is not None else None,
        }


class VectorEntry(models.Model):
    """One embedding, for the "database" vector-store backend (used when the app runs on
    PostgreSQL without a persistent disk). `space` is the embedding model's signature:
    vectors from different models are never compared."""

    space = models.CharField(max_length=100)
    vector_id = models.CharField(max_length=64)
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="vectors")
    embedding = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["space", "vector_id"], name="unique_vector_per_space")]
        indexes = [models.Index(fields=["space"])]

    def __str__(self) -> str:
        return f"{self.space}:{self.vector_id}"


@receiver(post_delete, sender=Document)
def _cleanup_document(sender, instance: Document, **kwargs) -> None:
    """Keep file storage and the vector store consistent however a document is deleted."""
    from . import vectorstore

    try:
        vectorstore.get_vector_store().delete_document(instance.pk)
    except Exception:  # noqa: BLE001 - deletion must not fail because of the index
        logger.exception("Could not remove vectors for document %s", instance.pk)
    if instance.file:
        instance.file.delete(save=False)
