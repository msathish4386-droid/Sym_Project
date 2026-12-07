from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    Application user with three roles, each including everything below it:

      user   asks questions, raises tickets
      staff  + ticket queue, closes tickets, user directory, edits normal users
      admin  + roles/activation/passwords/deletion, all accounts, transcripts, documents

    Django's own `is_staff` flag only controls the /admin/ database site; the app uses `role`.
    """

    class Role(models.TextChoices):
        ADMIN = "admin", "Administrator"
        STAFF = "staff", "Staff"
        USER = "user", "User"

    email = models.EmailField("email address", unique=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.USER, db_index=True)

    @property
    def is_admin_role(self) -> bool:
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def is_support_staff(self) -> bool:
        """Staff or above: may work the ticket queue and manage normal users."""
        return self.is_admin_role or self.role == self.Role.STAFF

    @property
    def role_label(self) -> str:
        return "Superuser" if self.is_superuser else self.get_role_display()

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)


class AuditLog(models.Model):
    """Who did what to whom. Names are copied so entries survive deleted accounts."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    actor_name = models.CharField(max_length=150)
    action = models.CharField(max_length=50, db_index=True)
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries"
    )
    target_name = models.CharField(max_length=150, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self) -> str:
        return f"{self.actor_name} {self.action} {self.target_name}".strip()

    @property
    def summary(self) -> str:
        parts = []
        for key, value in self.details.items():
            if isinstance(value, dict) and set(value) == {"from", "to"}:
                parts.append(f"{key}: {value['from'] or '—'} → {value['to'] or '—'}")
            else:
                parts.append(f"{key}: {value}")
        return "; ".join(parts)
