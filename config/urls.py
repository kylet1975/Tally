"""
Top-level URL routing. Each app owns its own `urls.py` and is mounted here.
"""
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.common.urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.habits.urls")),
    path("", include("apps.push.urls")),
    path("", include("apps.calendars.urls")),
    path("", include("apps.learn.urls")),
]
