# -*- coding: utf-8 -*-
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone
import uuid

User = settings.AUTH_USER_MODEL


class Team(models.Model):
    name = models.CharField(max_length=200)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="owned_teams")
    # --- Added: bind to Org unit (optional) ---
    source = models.CharField(max_length=20, default="custom",
                              choices=[("custom", "Custom"), ("org", "OrgUnit")])
    source_ref = models.IntegerField(null=True, blank=True, db_index=True)  # Department.id
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class TeamMember(models.Model):
    ROLE_CHOICES = (
        ("owner", "Owner"),
        ("manager", "Manager"),
        ("member", "Member"),
    )
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="team_memberships")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="member")

    class Meta:
        unique_together = ("team", "user")

    def __str__(self):
        return f"{self.team_id}:{self.user}({self.role})"


class Project(models.Model):
    STATUS = (
        ("active", "Active"),
        ("archived", "Archived"),
    )
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="projects")
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=STATUS, default="active")
    owner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="owned_projects")
    start_at = models.DateField(null=True, blank=True)
    due_at = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"P{self.pk}-{self.name}"


class Task(models.Model):
    STATUS = (
        ("todo", "To Do"),
        ("doing", "Doing"),
        ("blocked", "Blocked"),
        ("done", "Done"),
    )
    PRIORITY = (
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="tasks")
    assignee = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    title = models.CharField(max_length=255)
    desc = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="todo")
    priority = models.CharField(max_length=20, choices=PRIORITY, default="medium")
    due_at = models.DateField(null=True, blank=True)
    progress_pct = models.IntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    tags = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"T{self.pk}-{self.title}"


class ProgressUpdate(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="updates")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="progress_updates")
    percent = models.IntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    blockers = models.TextField(blank=True)
    content = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def apply_to_task(self):
        t = self.task
        if self.percent is not None:
            t.progress_pct = max(0, min(100, int(self.percent)))
            if t.progress_pct >= 100:
                t.status = "done"
        t.updated_at = timezone.now()
        t.save(update_fields=["progress_pct", "status", "updated_at"])


class Meeting(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="meetings")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="meetings")
    title = models.CharField(max_length=200)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    room_slug = models.SlugField(max_length=120, unique=True, db_index=True)
    recorded = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def gen_room_slug(team_id: int) -> str:
        return f"team-{team_id}-{uuid.uuid4().hex[:8]}"

    def __str__(self):
        return f"M{self.pk}-{self.title}"


# --- ProjectMetricSnapshot · final (merge of the two) ---
class ProjectMetricSnapshot(models.Model):
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="metric_snapshots"
    )
    team = models.ForeignKey(
        Team, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="metric_snapshots"
    )
    # 若以后改名为 snapshot_date，tasks.py 需同步；当前保持 date 字段并建索引
    date = models.DateField(db_index=True)

    # 统计
    todo = models.IntegerField(default=0)
    doing = models.IntegerField(default=0)
    done = models.IntegerField(default=0)
    blocked = models.IntegerField(default=0)

    # ✅ 若历史代码未使用 remaining，建议不要保留，更清晰
    # remaining = models.IntegerField(default=0)   # ← 仅当你确认需要时再打开

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("project", "date"),)            # 同一项目同一天一条
        indexes = [models.Index(fields=["project", "date"])]
        ordering = ("-date",)                                # 保留第一份里的倒序

    def __str__(self):
        return f"{self.project_id} @ {self.date} - T({self.todo})/D({self.doing})/X({self.done})/B({self.blocked})"
# --- end ---