# -*- coding: utf-8 -*-
from django.db import models
from django.conf import settings

class Goal(models.Model):
    STATUS_CHOICES = [
        ("todo", "To do"),
        ("doing", "In progress"),
        ("done", "Done"),
        ("blocked", "Blocked"),
    ]
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="goals")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="todo")
    progress = models.PositiveIntegerField(default=0)  # 0~100
    due_date = models.DateField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(default=3)  # 1=High 2=Med 3=Normal 4=Low
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["priority", "due_date", "-updated_at"]

    def __str__(self):
        return f"{self.title} ({self.owner})"
