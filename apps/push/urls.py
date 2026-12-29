from django.urls import path

from . import views

app_name = "push"

urlpatterns = [
    path("push/subscribe/", views.subscribe, name="subscribe"),
    path("push/unsubscribe/", views.unsubscribe, name="unsubscribe"),
    path("push/test/", views.send_test, name="test"),
]
