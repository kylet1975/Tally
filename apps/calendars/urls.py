from django.urls import path

from . import views

app_name = "calendars"

urlpatterns = [
    path("settings/calendars/", views.settings_page, name="settings"),
    path("calendars/<slug:provider_key>/connect/", views.connect, name="connect"),
    path("calendars/<slug:provider_key>/callback/", views.callback, name="callback"),
    path("calendars/<slug:provider_key>/disconnect/", views.disconnect, name="disconnect"),

    # Apple Calendar subscription feed — public, gated by signed `?token=`.
    path("calendars/ics/<int:user_id>/", views.ics_feed, name="ics_feed"),
]
