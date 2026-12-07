"""Project-level pages that do not belong to a single app."""
import logging

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

logger = logging.getLogger("suchitra")


@require_GET
def landing(request):
    return render(request, "landing.html")


@require_GET
def health(request):
    """Liveness/readiness probe for the hosting platform."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - any DB failure means "not healthy"
        logger.exception("Health check: database unavailable")
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})
