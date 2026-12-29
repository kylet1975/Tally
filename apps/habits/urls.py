from django.urls import path

from . import views

app_name = "habits"

urlpatterns = [
    path("today/", views.today, name="today"),
    path("today/pick/", views.pick_today, name="pick_today"),
    path("stats/", views.stats, name="stats"),
    path("analytics/<slug:slug>/", views.habit_analytics, name="habit_analytics"),

    path("library/", views.library, name="library"),

    path("habits/new/", views.habit_new, name="new"),
    path("habits/<int:tracker_id>/", views.habit_edit, name="edit"),
    path("habits/<int:tracker_id>/archive/", views.habit_archive, name="archive"),
    path("habits/<int:tracker_id>/entries/", views.log_entry, name="log_entry"),
    path("habits/<int:tracker_id>/arm/", views.arm_entry, name="arm_entry"),
    path("entries/<int:entry_id>/note/", views.save_note, name="save_note"),

    # PWA — see Phase F / #8
    path("pwa/install/", views.pwa_install, name="pwa_install"),
    path("t/<slug:slug>/", views.tracker_focus, name="tracker_focus"),
    path("t/<slug:slug>/focus/", views.focus_detail, name="focus_detail"),
    path("t/<slug:slug>/apply/<slug:lesson_slug>/", views.apply_lesson, name="apply_lesson"),
    path("t/<slug:slug>/condition/<str:when>/add/", views.condition_add, name="condition_add"),
    path("t/<slug:slug>/condition/<str:when>/remove/", views.condition_remove, name="condition_remove"),
]
