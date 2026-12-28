from django.urls import path

from . import views


app_name = "portal"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("notifications/", views.notifications, name="notifications"),
    path("history/", views.history, name="history"),
    path("qris/<int:pk>/image/", views.qris_image, name="qris_image"),
]
