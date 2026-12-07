"""Document management: administrators only (page views + a small JSON API)."""
import logging

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from accounts.permissions import IsAdminRole, admin_required

from . import services
from .forms import UploadForm
from .models import Document

logger = logging.getLogger("suchitra")


class UploadThrottle(UserRateThrottle):
    scope = "upload"


def _document_dict(doc: Document) -> dict:
    return {
        "id": doc.pk,
        "title": doc.title,
        "original_name": doc.original_name,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "status": doc.status,
        "error_message": doc.error_message,
        "page_count": doc.page_count,
        "chunk_count": doc.chunk_count,
        "visibility": doc.visibility,
        "created_at": doc.created_at.isoformat(),
    }


def _ingest(request, upload, title, visibility) -> Document:
    if upload.size > services.settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise services.DocumentRejected(f"The file is larger than {services.settings.MAX_UPLOAD_MB} MB.")
    document = services.create_document(
        name=upload.name, data=upload.read(), title=title, visibility=visibility, uploaded_by=request.user
    )
    services.schedule_processing(document)
    return document


@admin_required
@require_http_methods(["GET", "POST"])
def document_list(request):
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            document = _ingest(request, form.cleaned_data["file"], form.cleaned_data["title"],
                               form.cleaned_data["visibility"])
        except services.DocumentRejected as exc:
            form.add_error("file", str(exc))
        else:
            messages.success(request, f"“{document.title}” uploaded. Indexing has started.")
            return redirect("documents:list")
    return render(request, "documents/list.html", {"form": form, "documents": Document.objects.all()})


@admin_required
@require_POST
def document_delete(request, pk):
    document = get_object_or_404(Document, pk=pk)
    title = document.title
    document.delete()  # post_delete signal removes the file and vectors
    messages.success(request, f"“{title}” deleted.")
    return redirect("documents:list")


@admin_required
@require_POST
def document_reprocess(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if document.status == Document.Status.PROCESSING:
        messages.warning(request, "This document is already being processed.")
    else:
        document.status = Document.Status.PENDING
        document.save(update_fields=["status", "updated_at"])
        services.schedule_processing(document)
        messages.success(request, f"Re-indexing “{document.title}”.")
    return redirect("documents:list")


@api_view(["GET"])
@permission_classes([IsAdminRole])
def api_list(request):
    return Response({"documents": [_document_dict(d) for d in Document.objects.all()]})


@api_view(["POST"])
@permission_classes([IsAdminRole])
@parser_classes([MultiPartParser])
@throttle_classes([UploadThrottle])
def api_upload(request):
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"error": "No file was provided."}, status=status.HTTP_400_BAD_REQUEST)
    visibility = request.data.get("visibility", Document.Visibility.ALL)
    if visibility not in Document.Visibility.values:
        return Response({"error": "Invalid visibility."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        document = _ingest(request, upload, request.data.get("title", ""), visibility)
    except services.DocumentRejected as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_document_dict(document), status=status.HTTP_201_CREATED)
