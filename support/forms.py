from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import Ticket, TicketReply


class TicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ("subject", "description")
        widgets = {
            "subject": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 6}),
        }


class ReplyForm(forms.ModelForm):
    class Meta:
        model = TicketReply
        fields = ("body",)
        labels = {"body": "Reply"}
        widgets = {"body": forms.Textarea(attrs={"class": "form-control", "rows": 4})}


class TicketManageForm(forms.ModelForm):
    """Staff-only: change status and assignee."""

    class Meta:
        model = Ticket
        fields = ("status", "assigned_to")
        widgets = {
            "status": forms.Select(attrs={"class": "form-select"}),
            "assigned_to": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["assigned_to"].queryset = User.objects.filter(
            Q(role__in=[User.Role.STAFF, User.Role.ADMIN]) | Q(is_superuser=True), is_active=True
        ).order_by("username")
        self.fields["assigned_to"].required = False
