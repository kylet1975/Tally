from django.contrib import admin

from .models import PushSubscription


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "user_agent", "endpoint_short", "created_at")
    search_fields = ("user__email", "endpoint", "user_agent")
    readonly_fields = ("endpoint", "p256dh", "auth", "user_agent", "created_at")
    autocomplete_fields = ("user",)

    def endpoint_short(self, obj):
        return obj.endpoint[:60] + ("…" if len(obj.endpoint) > 60 else "")
    endpoint_short.short_description = "endpoint"
