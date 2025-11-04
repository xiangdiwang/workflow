from django.contrib import admin
from .models_meetings import MeetingActionItem  # 只导入新增的

@admin.register(MeetingActionItem)
class MeetingActionItemAdmin(admin.ModelAdmin):
    list_display = ("id", "meeting", "title", "status", "assignee", "due_date")
    list_filter = ("status", "due_date")
    search_fields = ("title",)
