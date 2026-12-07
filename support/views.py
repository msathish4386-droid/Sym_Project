from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from accounts.permissions import admin_required, audit, staff_required
from assistant.models import ChatMessage

from . import notifications
from .forms import ReplyForm, TicketForm, TicketManageForm
from .models import Ticket, TicketReply


@login_required
def ticket_list(request):
    page = Paginator(request.user.tickets.all(), 20).get_page(request.GET.get("page"))
    return render(request, "support/list.html", {"page": page, "staff_view": False})


@staff_required
def ticket_queue(request):
    tickets = Ticket.objects.select_related("user", "assigned_to")
    status = request.GET.get("status", "active")
    if status == "active":
        tickets = tickets.filter(status__in=[Ticket.Status.OPEN, Ticket.Status.IN_PROGRESS])
    elif status in Ticket.Status.values:
        tickets = tickets.filter(status=status)
    if request.GET.get("mine"):
        tickets = tickets.filter(assigned_to=request.user)
    page = Paginator(tickets, 20).get_page(request.GET.get("page"))
    return render(request, "support/list.html", {
        "page": page, "staff_view": True, "status": status, "statuses": Ticket.Status.choices,
    })


@login_required
@require_http_methods(["GET", "POST"])
def ticket_create(request):
    related = None
    message_id = request.GET.get("message") or request.POST.get("message")
    if message_id and str(message_id).isdigit():
        # Escalating an assistant answer: only the user's own messages can be attached.
        related = ChatMessage.objects.filter(
            pk=message_id, session__user=request.user, role=ChatMessage.Role.ASSISTANT
        ).first()

    initial = {}
    if related:
        question = related.session.messages.filter(role=ChatMessage.Role.USER, created_at__lte=related.created_at).last()
        if question:
            initial = {"subject": question.content[:200], "description": question.content}

    form = TicketForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        ticket = form.save(commit=False)
        ticket.user = request.user
        ticket.related_message = related
        ticket.save()
        notifications.ticket_created(request, ticket)
        messages.success(request, f"Ticket #{ticket.pk} created. Staff will reply here and by email.")
        return redirect("support:detail", pk=ticket.pk)
    return render(request, "support/create.html", {"form": form, "related": related})


@login_required
@require_http_methods(["GET", "POST"])
def ticket_detail(request, pk):
    ticket = get_object_or_404(Ticket.objects.select_related("user", "assigned_to", "related_message"), pk=pk)
    if not ticket.can_view(request.user):
        raise Http404  # don't reveal that the ticket exists
    reply_form = ReplyForm(request.POST or None)
    if request.method == "POST" and reply_form.is_valid():
        if ticket.status == Ticket.Status.CLOSED:
            messages.error(request, "This ticket is closed.")
            return redirect("support:detail", pk=pk)
        reply = reply_form.save(commit=False)
        reply.ticket = ticket
        reply.author = request.user
        reply.is_staff_reply = request.user.is_support_staff and request.user.pk != ticket.user_id
        reply.save()
        if reply.is_staff_reply and ticket.status == Ticket.Status.OPEN:
            ticket.status = Ticket.Status.IN_PROGRESS
        elif not reply.is_staff_reply and ticket.status == Ticket.Status.RESOLVED:
            ticket.status = Ticket.Status.OPEN  # the user says it isn't resolved
        ticket.save()
        notifications.reply_added(request, reply)
        return redirect("support:detail", pk=pk)
    return render(request, "support/detail.html", {
        "ticket": ticket,
        "replies": ticket.replies.select_related("author"),
        "reply_form": reply_form,
        "manage_form": TicketManageForm(instance=ticket) if request.user.is_support_staff else None,
        "can_close": ticket.can_close(request.user),
    })


@staff_required
@require_POST
def ticket_manage(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk)
    old = {"status": ticket.status, "assigned_to": ticket.assigned_to.username if ticket.assigned_to else ""}
    form = TicketManageForm(request.POST, instance=ticket)
    if form.is_valid():
        ticket = form.save()
        new = {"status": ticket.status, "assigned_to": ticket.assigned_to.username if ticket.assigned_to else ""}
        changes = {k: {"from": old[k], "to": new[k]} for k in old if old[k] != new[k]}
        if changes:
            audit(request.user, "ticket.update", ticket.user, ticket=ticket.pk, **changes)
        if ticket.status != old["status"]:
            notifications.status_changed(request, ticket)
        messages.success(request, "Ticket updated.")
    else:
        messages.error(request, "Could not update the ticket.")
    return redirect("support:detail", pk=pk)


@login_required
@require_POST
def ticket_close(request, pk):
    """The requester, or any staff member, can close a ticket."""
    ticket = get_object_or_404(Ticket, pk=pk)
    if not ticket.can_view(request.user):
        raise Http404
    if not ticket.can_close(request.user):
        messages.info(request, "This ticket is already closed.")
        return redirect("support:detail", pk=pk)
    by_owner = request.user.pk == ticket.user_id
    ticket.status = Ticket.Status.CLOSED
    ticket.save(update_fields=["status", "updated_at"])
    TicketReply.objects.create(
        ticket=ticket, author=request.user, is_staff_reply=not by_owner,
        body="Closed by the requester." if by_owner else "Closed by staff.",
    )
    if not by_owner:
        audit(request.user, "ticket.close", ticket.user, ticket=ticket.pk)
        notifications.status_changed(request, ticket)
    messages.success(request, "Ticket closed.")
    return redirect("support:detail", pk=pk)


@admin_required
@require_POST
def ticket_delete(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk)
    audit(request.user, "ticket.delete", ticket.user, ticket=ticket.pk, subject=ticket.subject)
    ticket.delete()
    messages.success(request, f"Ticket #{pk} deleted.")
    return redirect("support:queue")
