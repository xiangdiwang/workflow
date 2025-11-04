# -*- coding: utf-8 -*-
"""
协作域 Celery 任务：与 settings.CELERY_BEAT_SCHEDULE 中的任务名对应。
- standup_reminder_daily：每天 09:30 统计各团队未提交进度的成员并（示例）打印/后续可对接站内信或邮件。
- snapshot_project_metrics：每天 02:00 采样项目指标做快照（如启用 ProjectMetricSnapshot）。

注意：这里用 @shared_task，Celery app 由项目根 celery.py 自动发现（若你已配置）。
"""
from __future__ import annotations
from datetime import date
from celery import shared_task
from django.utils import timezone
from django.db.models import Count

from .models_collab import Team, Project, Task, ProgressUpdate, ProjectMetricSnapshot


@shared_task(name="workflow.tasks_collab.standup_reminder_daily")
def standup_reminder_daily():
    today = timezone.now().date()
    out = []
    for team in Team.objects.all().only("id", "name"):
        updates = (
            ProgressUpdate.objects.filter(task__project__team=team, created_at__date=today)
            .values("author").distinct()
        )
        done_user_ids = {row["author"] for row in updates}
        # 简化：仅按显式 TeamMember 统计（若你要连带 Org 子树，可在此接入 org_adapter）
        member_ids = set(team.members.values_list("user_id", flat=True))
        missing = sorted(member_ids - done_user_ids)
        if missing:
            out.append((team.id, team.name, missing))
    # 现在先打印到日志；后续可改为创建站内信/通知记录
    return {"date": str(today), "teams_missing": out}


@shared_task(name="workflow.tasks_collab.snapshot_project_metrics")
def snapshot_project_metrics():
    today = date.today()
    for project in Project.objects.all().only("id"):
        base = Task.objects.filter(project=project)
        remaining = base.exclude(status="done").count()
        todo = base.filter(status="todo").count()
        doing = base.filter(status__in=["doing", "blocked"]).count()
        done = base.filter(status="done").count()
        ProjectMetricSnapshot.objects.update_or_create(
            project=project, date=today,
            defaults=dict(remaining=remaining, todo=todo, doing=doing, done=done)
        )
    return {"snapshots": ProjectMetricSnapshot.objects.filter(date=today).count()}