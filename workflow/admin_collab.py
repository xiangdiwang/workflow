from django.contrib import admin
from .models_collab import Team, TeamMember, Project, Task, ProgressUpdate, Meeting, ProjectMetricSnapshot

@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "created_at")

@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ("id", "team", "user", "role")
    list_filter = ("role",)

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "team", "status", "owner", "start_at", "due_at")
    list_filter = ("status",)

@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "project", "assignee", "status", "priority", "progress_pct", "due_at")
    list_filter = ("status", "priority")
    search_fields = ("title",)

@admin.register(ProgressUpdate)
class ProgressUpdateAdmin(admin.ModelAdmin):
    list_display = ("id", "task", "author", "percent", "created_at")
    search_fields = ("blockers", "content")

@admin.register(Meeting)
class MeetingAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "team", "project", "start_at", "end_at", "room_slug", "recorded")

@admin.register(ProjectMetricSnapshot)
class SnapshotAdmin(admin.ModelAdmin):
    list_display = ("id", "project", "date", "remaining", "todo", "doing", "done")
    list_filter = ("date",)
