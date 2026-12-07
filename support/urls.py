from django.urls import path

from . import views

app_name = "support"

urlpatterns = [
    path("", views.ticket_list, name="list"),
    path("queue/", views.ticket_queue, name="queue"),
    path("new/", views.ticket_create, name="create"),
    path("<int:pk>/", views.ticket_detail, name="detail"),
    path("<int:pk>/manage/", views.ticket_manage, name="manage"),
    path("<int:pk>/close/", views.ticket_close, name="close"),
    path("<int:pk>/delete/", views.ticket_delete, name="delete"),
]
