from django.contrib.auth.views import LogoutView
from django.urls import path

from . import staff_views, views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("login/", views.RateLimitedLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("profile/", views.profile, name="profile"),
    # Staff and admin user management
    path("manage/users/", staff_views.user_list, name="manage-users"),
    path("manage/users/<int:pk>/", staff_views.user_detail, name="manage-user"),
    path("manage/users/<int:pk>/edit/", staff_views.user_edit, name="manage-user-edit"),
    path("manage/users/<int:pk>/role/", staff_views.user_role, name="manage-user-role"),
    path("manage/users/<int:pk>/toggle-active/", staff_views.user_toggle_active, name="manage-user-toggle"),
    path("manage/users/<int:pk>/password/", staff_views.user_set_password, name="manage-user-password"),
    path("manage/users/<int:pk>/delete/", staff_views.user_delete, name="manage-user-delete"),
    path("manage/conversations/<int:session_id>/", staff_views.conversation, name="manage-conversation"),
    path("manage/audit/", staff_views.audit_log, name="audit-log"),
]
