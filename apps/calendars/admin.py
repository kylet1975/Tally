from django.contrib import admin

from .models import CalendarConnection, CalendarEventRef


@admin.register(CalendarConnection)
class CalendarConnectionAdmin(admin.ModelAdmin):
    list_display = ("user", "provider", "account_email", "expires_at", "created_at")
    list_filter = ("provider",)
    search_fields = ("user__email", "account_email")
    autocomplete_fields = ("user",)
    readonly_fields = (
        "access_token_encrypted", "refresh_token_encrypted",
        "created_at", "updated_at",
    )


@admin.register(CalendarEventRef)
class CalendarEventRefAdmin(admin.ModelAdmin):
    list_display = ("tracker", "connection", "provider_event_id", "updated_at")
    search_fields = ("tracker__name", "connection__user__email", "provider_event_id")
    autocomplete_fields = ("tracker", "connection")
    readonly_fields = ("created_at", "updated_at")
