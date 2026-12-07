from django.contrib import admin

from .models import Ticket, TicketReply


class TicketReplyInline(admin.TabularInline):
    model = TicketReply
    extra = 0


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "user", "status", "assigned_to", "updated_at")
    list_filter = ("status",)
    search_fields = ("subject", "description", "user__username", "user__email")
    inlines = [TicketReplyInline]
