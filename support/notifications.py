"""Ticket emails. Failures are logged, never raised: a mail outage must not lose a ticket."""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db.models import Q
from django.urls import reverse

logger = logging.getLogger("suchitra")


def _staff_recipients(ticket) -> list[str]:
    if ticket.assigned_to and ticket.assigned_to.email:
        return [ticket.assigned_to.email]
    User = get_user_model()
    emails = list(
        User.objects.filter(Q(role__in=[User.Role.STAFF, User.Role.ADMIN]) | Q(is_superuser=True), is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )
    if not emails and settings.SUPPORT_FALLBACK_EMAIL:
        emails = [settings.SUPPORT_FALLBACK_EMAIL]
    return emails


def _send(subject: str, body: str, recipients: list[str]) -> None:
    if not recipients:
        logger.warning("No recipients for notification %r", subject)
        return
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, recipients, fail_silently=False)
    except Exception:  # noqa: BLE001
        logger.exception("Failed to send notification %r", subject)


def _link(request, ticket) -> str:
    path = reverse("support:detail", args=[ticket.pk])
    return request.build_absolute_uri(path) if request else path


def ticket_created(request, ticket) -> None:
    _send(
        f"[Suchitra.ai] New ticket #{ticket.pk}: {ticket.subject}",
        f"{ticket.user.get_full_name() or ticket.user.username} raised a ticket:\n\n{ticket.description}\n\n{_link(request, ticket)}",
        _staff_recipients(ticket),
    )


def reply_added(request, reply) -> None:
    ticket = reply.ticket
    if reply.is_staff_reply:
        recipients = [ticket.user.email] if ticket.user.email else []
        subject = f"[Suchitra.ai] Staff replied to your ticket #{ticket.pk}"
    else:
        recipients = _staff_recipients(ticket)
        subject = f"[Suchitra.ai] New reply on ticket #{ticket.pk}"
    _send(subject, f"{reply.body}\n\n{_link(request, ticket)}", recipients)


def status_changed(request, ticket) -> None:
    if ticket.user.email:
        _send(
            f"[Suchitra.ai] Ticket #{ticket.pk} is now {ticket.get_status_display().lower()}",
            f"Your ticket “{ticket.subject}” is now {ticket.get_status_display().lower()}.\n\n{_link(request, ticket)}",
            [ticket.user.email],
        )
