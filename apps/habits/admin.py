from django.contrib import admin

from .models import ConditionObligation, HabitCondition, HabitTemplate, Tracker


@admin.register(HabitTemplate)
class HabitTemplateAdmin(admin.ModelAdmin):
    list_display = ("sort_order", "icon", "name", "category", "default_target", "default_unit")
    list_display_links = ("name",)
    list_editable = ("sort_order",)
    list_filter = ("category",)
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Tracker)
class TrackerAdmin(admin.ModelAdmin):
    list_display = (
        "name", "user", "target", "unit", "cadence",
        "reminder_time", "archived_at", "created_at",
    )
    list_filter = ("cadence", "archived_at", "template")
    search_fields = ("name", "slug", "user__email")
    autocomplete_fields = ("user", "template")
    readonly_fields = ("slug", "created_at")
    fieldsets = (
        (None, {"fields": ("user", "template", "name", "slug", "why")}),
        ("Target", {"fields": ("target", "unit", "cadence", "reminder_time")}),
        ("Status", {"fields": ("archived_at", "created_at")}),
    )


@admin.register(HabitCondition)
class HabitConditionAdmin(admin.ModelAdmin):
    list_display = ("source", "when", "target", "grace_days", "created_at")
    list_filter = ("when",)
    search_fields = ("source__name", "target__name", "source__user__email")
    autocomplete_fields = ("source", "target")


@admin.register(ConditionObligation)
class ConditionObligationAdmin(admin.ModelAdmin):
    list_display = (
        "condition", "source_missed_date", "due_date",
        "resolved_at", "expired_at", "created_at",
    )
    list_filter = ("resolved_at", "expired_at")
    search_fields = ("condition__source__name", "condition__target__name")
    readonly_fields = ("created_at",)
