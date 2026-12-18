from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/state", views.api_state, name="api_state"),
    path("api/tick", views.api_tick, name="api_tick"),
    path("api/command", views.api_command, name="api_command"),
]
