# workflow/urls_kanban.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views_kanban import TaskViewSet

router = DefaultRouter()
router.register(r"kanban/cards", TaskViewSet, basename="kanban-cards")

urlpatterns = [
    path("", include(router.urls)),
]