# workflow/urls_meetings.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views_meetings import MeetingViewSet

router = DefaultRouter()
router.register(r"meetings", MeetingViewSet, basename="meetings")

urlpatterns = [
    path("", include(router.urls)),
]