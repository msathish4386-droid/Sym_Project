import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .forms import LoginForm, ProfileForm, RegistrationForm, StyledPasswordChangeForm

logger = logging.getLogger("suchitra")


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("assistant:chat")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Welcome! Your account has been created.")
        return redirect("assistant:chat")
    return render(request, "accounts/register.html", {"form": form})


class RateLimitedLoginView(LoginView):
    """Django's LoginView plus a lockout after repeated failures (per IP + username)."""

    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def _cache_key(self) -> str:
        ip = self.request.META.get("REMOTE_ADDR", "unknown")
        username = (self.request.POST.get("username") or "").strip().lower()
        return f"login-failures:{ip}:{username}"

    def post(self, request, *args, **kwargs):
        if cache.get(self._cache_key(), 0) >= settings.LOGIN_FAILURE_LIMIT:
            # Do not validate the form at all: validation would attempt authentication.
            context = self.get_context_data(form=self.authentication_form(request))
            context["lockout_message"] = "Too many failed attempts. Please try again in a few minutes."
            return self.render_to_response(context, status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        key = self._cache_key()
        failures = cache.get(key, 0) + 1
        cache.set(key, failures, settings.LOGIN_LOCKOUT_SECONDS)
        if failures >= settings.LOGIN_FAILURE_LIMIT:
            logger.warning("Login locked out for key %s", key)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._cache_key())
        return super().form_valid(form)


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    profile_form = ProfileForm(instance=request.user)
    password_form = StyledPasswordChangeForm(user=request.user)

    if request.method == "POST":
        if request.POST.get("action") == "password":
            password_form = StyledPasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Password updated.")
                return redirect("accounts:profile")
        else:
            profile_form = ProfileForm(request.POST, instance=request.user)
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, "Profile updated.")
                return redirect("accounts:profile")

    stats = {
        "conversations": request.user.chat_sessions.count(),
        "tickets": request.user.tickets.count(),
    }
    return render(
        request,
        "accounts/profile.html",
        {"profile_form": profile_form, "password_form": password_form, "stats": stats},
    )
