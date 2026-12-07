from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, SetPasswordForm, UserCreationForm

from .models import User


class BootstrapFormMixin:
    """Adds Bootstrap CSS classes to every widget, so templates stay simple."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)


class RegistrationForm(BootstrapFormMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email", "first_name", "last_name")

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    pass


class ProfileForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class StyledPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    pass


# --- Staff / admin user management ------------------------------------------------

class UserEditForm(BootstrapFormMixin, forms.ModelForm):
    """Staff and admins editing another account's identity fields."""

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def changes(self) -> dict:
        """{field: {"from": old, "to": new}} for the audit log; call after is_valid()."""
        return {
            name: {"from": self.initial.get(name, ""), "to": self.cleaned_data[name]}
            for name in self.changed_data
        }


class RoleForm(BootstrapFormMixin, forms.Form):
    role = forms.ChoiceField(choices=User.Role.choices)


class AdminSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    """Admin sets a new password; the user's existing sessions are signed out."""


class UserFilterForm(forms.Form):
    q = forms.CharField(required=False, widget=forms.TextInput(
        attrs={"class": "form-control form-control-sm", "placeholder": "Search name, username or email"}))
    role = forms.ChoiceField(required=False, choices=[("", "All roles"), *User.Role.choices],
                             widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    status = forms.ChoiceField(required=False, choices=[("", "Active & inactive"), ("active", "Active"),
                                                        ("inactive", "Deactivated")],
                               widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
