# workflow/models_meetings.py
from django.db import models
from django.contrib.auth import get_user_model

# 关键：复用你已有的 Meeting、Task，避免重名冲突
from .models_collab import Meeting, Task  # ← 这里导入现有模型

User = get_user_model()

class MeetingActionItem(models.Model):
    STATUS = (("todo","To Do"),("doing","Doing"),("done","Done"))
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="action_items")
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    assignee = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="action_items")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="todo")
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="action_items_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "-id"]

    def __str__(self):
        return f"[{self.status}] {self.title}"
