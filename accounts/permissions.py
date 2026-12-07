"""
Role checks shared by page views (decorators) and API views (DRF permissions), plus the
rules for who may change which account. Keep every "who can do what" decision here.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import AuditLog, User


class IsAdminRole(BasePermission):
    message = "Administrator access is required."

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated and request.user.is_admin_role)


def _role_required(check):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not check(request.user):
                raise PermissionDenied  # 403, not a login redirect: the user is signed in
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator


admin_required = _role_required(lambda user: user.is_admin_role)
staff_required = _role_required(lambda user: user.is_support_staff)


# --- Account management rules -------------------------------------------------------

def can_edit_profile(actor: User, target: User) -> bool:
    """Edit username / name / email of another account."""
    if actor.pk == target.pk:
        return False  # own details are changed on the profile page
    if target.is_superuser and not actor.is_superuser:
        return False
    if actor.is_admin_role:
        return True
    return actor.is_support_staff and target.role == User.Role.USER


def can_administer(actor: User, target: User) -> bool:
    """Change role, activate/deactivate, set password, delete.

    Admins can never do these to themselves. Because the acting admin always remains an
    active admin, this also guarantees the system can't be left without an administrator.
    """
    if actor.pk == target.pk or not actor.is_admin_role:
        return False
    return actor.is_superuser or not target.is_superuser


def can_view_transcripts(actor: User) -> bool:
    return actor.is_admin_role


def audit(actor, action: str, target: User | None = None, **details) -> AuditLog:
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        actor_name=getattr(actor, "username", "") or "system",
        action=action,
        target_user=target,
        target_name=target.username if target else "",
        details=details,
    )
