"""User directory and account management for staff and administrators.

Every mutating view re-checks the per-target rule (`can_edit_profile` / `can_administer`)
server-side, so hiding buttons in the template is never the only protection.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from assistant.models import ChatMessage, ChatSession

from .forms import AdminSetPasswordForm, RoleForm, UserEditForm, UserFilterForm
from .models import AuditLog, User
from .permissions import (
    admin_required, audit, can_administer, can_edit_profile, can_view_transcripts, staff_required,
)


@staff_required
def user_list(request):
    form = UserFilterForm(request.GET or None)
    users = User.objects.annotate(
        n_sessions=Count("chat_sessions", distinct=True), n_tickets=Count("tickets", distinct=True)
    ).order_by("-date_joined")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            users = users.filter(
                Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
            )
        if form.cleaned_data["role"]:
            users = users.filter(role=form.cleaned_data["role"])
        if form.cleaned_data["status"]:
            users = users.filter(is_active=form.cleaned_data["status"] == "active")
    page = Paginator(users, 25).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "accounts/manage/user_list.html", {"form": form, "page": page, "query": query.urlencode()})


@staff_required
def user_detail(request, pk):
    target = get_object_or_404(User, pk=pk)
    actor = request.user
    sessions = target.chat_sessions.annotate(n_messages=Count("messages"))[:20]
    answers = ChatMessage.objects.filter(session__user=target, role=ChatMessage.Role.ASSISTANT)
    context = {
        "target": target,
        "sessions": sessions,
        "tickets": target.tickets.all()[:20],
        "stats": {
            "conversations": target.chat_sessions.count(),
            "questions": answers.count(),
            "not_found": answers.filter(status="not_found").count(),
            "tickets_open": target.tickets.filter(status__in=["open", "in_progress"]).count(),
        },
        "can_edit": can_edit_profile(actor, target),
        "can_administer": can_administer(actor, target),
        "can_view_transcripts": can_view_transcripts(actor),
        "edit_form": UserEditForm(instance=target) if can_edit_profile(actor, target) else None,
        "role_form": RoleForm(initial={"role": target.role}) if can_administer(actor, target) else None,
        "password_form": AdminSetPasswordForm(target) if can_administer(actor, target) else None,
        "audit_entries": AuditLog.objects.filter(target_user=target)[:25] if actor.is_admin_role else None,
    }
    return render(request, "accounts/manage/user_detail.html", context)


def _target_or_403(request, pk, rule):
    target = get_object_or_404(User, pk=pk)
    if not rule(request.user, target):
        raise PermissionDenied
    return target


@staff_required
@require_POST
def user_edit(request, pk):
    target = _target_or_403(request, pk, can_edit_profile)
    form = UserEditForm(request.POST, instance=target)
    if form.is_valid():
        changes = form.changes()
        if changes:
            form.save()
            audit(request.user, "user.edit", target, **changes)
            messages.success(request, f"Updated {target.username}.")
        else:
            messages.info(request, "Nothing changed.")
    else:
        errors = "; ".join(f"{field}: {' '.join(errs)}" for field, errs in form.errors.items())
        messages.error(request, f"Could not update: {errors}")
    return redirect("accounts:manage-user", pk=pk)


@admin_required
@require_POST
def user_role(request, pk):
    target = _target_or_403(request, pk, can_administer)
    form = RoleForm(request.POST)
    if form.is_valid() and not target.is_superuser:
        old = target.role
        target.role = form.cleaned_data["role"]
        if target.role != old:
            target.save(update_fields=["role"])
            audit(request.user, "user.role", target, role={"from": old, "to": target.role})
            messages.success(request, f"{target.username} is now {target.get_role_display()}.")
    elif target.is_superuser:
        messages.error(request, "A superuser is always an administrator.")
    return redirect("accounts:manage-user", pk=pk)


@admin_required
@require_POST
def user_toggle_active(request, pk):
    target = _target_or_403(request, pk, can_administer)
    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])  # Django signs out inactive users on their next request
    audit(request.user, "user.activate" if target.is_active else "user.deactivate", target)
    messages.success(request, f"{target.username} {'reactivated' if target.is_active else 'deactivated'}.")
    return redirect("accounts:manage-user", pk=pk)


@admin_required
@require_POST
def user_set_password(request, pk):
    target = _target_or_403(request, pk, can_administer)
    form = AdminSetPasswordForm(target, request.POST)
    if form.is_valid():
        form.save()  # changes the session hash, so the user's existing sessions end
        audit(request.user, "user.set_password", target)
        messages.success(request, f"Password for {target.username} changed. Share it with them securely.")
    else:
        errors = " ".join(e for errs in form.errors.values() for e in errs)
        messages.error(request, f"Password not changed: {errors}")
    return redirect("accounts:manage-user", pk=pk)


@admin_required
@require_POST
def user_delete(request, pk):
    target = _target_or_403(request, pk, can_administer)
    if request.POST.get("confirm_username") != target.username:
        messages.error(request, "Type the username exactly to confirm deletion.")
        return redirect("accounts:manage-user", pk=pk)
    username = target.username
    with transaction.atomic():
        audit(request.user, "user.delete", target, email=target.email, role=target.role)
        target.delete()  # cascades to the user's conversations and tickets
    messages.success(request, f"Deleted {username} and their conversations and tickets.")
    return redirect("accounts:manage-users")


@admin_required
def conversation(request, session_id):
    session = get_object_or_404(ChatSession.objects.select_related("user"), pk=session_id)
    audit(request.user, "conversation.view", session.user, conversation=session.pk)
    return render(request, "accounts/manage/conversation.html", {"session": session, "chat_messages": session.messages.all()})


@admin_required
def audit_log(request):
    entries = AuditLog.objects.select_related("actor", "target_user")
    action = request.GET.get("action", "")
    if action:
        entries = entries.filter(action__startswith=action)
    page = Paginator(entries, 50).get_page(request.GET.get("page"))
    actions = AuditLog.objects.values_list("action", flat=True).distinct().order_by("action")
    return render(request, "accounts/manage/audit_log.html", {"page": page, "action": action, "actions": actions})
