from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuditLog, User


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor_name", "action", "target_name")
    list_filter = ("action",)
    search_fields = ("actor_name", "target_name")
    readonly_fields = ("actor", "actor_name", "action", "target_user", "target_name", "details", "created_at")

    def has_add_permission(self, request):  # the log is append-only from the app
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(User)
class AppUserAdmin(UserAdmin):
    list_display = ("username", "email", "role", "is_staff", "is_active", "date_joined")
    list_filter = ("role", "is_staff", "is_active")
    fieldsets = UserAdmin.fieldsets + (("Application role", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Application role", {"fields": ("email", "role")}),)
