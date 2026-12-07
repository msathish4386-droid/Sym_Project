from django.contrib import admin

from .models import Document, DocumentChunk


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "status", "visibility", "page_count", "chunk_count", "created_at")
    list_filter = ("status", "visibility", "file_type")
    search_fields = ("title", "original_name")
    readonly_fields = ("sha256", "file_size", "page_count", "chunk_count", "used_ocr", "processed_at", "error_message")


@admin.register(DocumentChunk)
class DocumentChunkAdmin(admin.ModelAdmin):
    list_display = ("document", "index", "policy_title", "section", "page_start", "status")
    list_filter = ("status", "document")
    search_fields = ("policy_title", "policy_number", "section", "text")
