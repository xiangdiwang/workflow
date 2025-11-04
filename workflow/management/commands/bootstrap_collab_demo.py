# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import List, Optional

from django.core.management.base import BaseCommand, CommandParser
from django.contrib.auth import get_user_model
from django.apps import apps
from django.conf import settings

from workflow.models_collab import (
    Team, TeamMember, Project, Task, ProgressUpdate
)
from workflow import org_adapter
from workflow.tasks_collab import standup_reminder_daily, snapshot_project_metrics

User = get_user_model()


def pick_owner(owner_id: Optional[int]) -> User:
    if owner_id:
        return User.objects.get(id=owner_id)
    su = User.objects.filter(is_superuser=True).order_by("id").first()
    if su:
        return su
    return User.objects.order_by("id").first()


def ensure_team_from_org(owner: User, dept_id: Optional[int], team_name: str, team_id: Optional[int]) -> Team:
    if team_id:
        return Team.objects.get(id=team_id)
    if dept_id:
        team = Team.objects.create(name=team_name, owner=owner, source="org", source_ref=dept_id)
        # 自动把 org 子树成员加入 TeamMember
        ORG_ROLE_MODEL = getattr(settings, "ORG_ROLE_MODEL", "workflow.DepartmentMember")
        DeptMember = apps.get_model(*ORG_ROLE_MODEL.split(".", 1))
        ids = org_adapter.subtree_ids(dept_id)
        q = DeptMember.objects.filter(department_id__in=ids).values_list("user_id", flat=True)
        user_ids = set(q)
        members = [TeamMember(team=team, user_id=uid, role="member") for uid in user_ids]
        if members:
            TeamMember.objects.bulk_create(members, ignore_conflicts=True)
        return team
    # 无 org 绑定时，建一个纯 Team
    return Team.objects.create(name=team_name, owner=owner)


def ensure_project(owner: User, team: Team, name: str) -> Project:
    return Project.objects.create(team=team, name=name, owner=owner)


def create_tasks(project: Project, assignees: List[int]) -> List[Task]:
    tasks: List[Task] = []
    assignee1 = assignees[0] if assignees else None
    t1 = Task.objects.create(
        project=project,
        assignee_id=assignee1,
        title="初始化仓库",
        desc="创建仓库与基础分支，配置 CI",
        status="doing",
        priority="medium",
        progress_pct=0,
        tags=[],
    )
    tasks.append(t1)
    t2 = Task.objects.create(
        project=project,
        title="撰写 README",
        desc="README 与贡献指南",
        status="todo",
        priority="low",
        progress_pct=0,
        tags=["docs"],
    )
    tasks.append(t2)
    return tasks


def submit_one_progress(task: Task, author_id: Optional[int]) -> Optional[ProgressUpdate]:
    if not author_id:
        return None
    return ProgressUpdate.objects.create(
        task=task,
        author_id=author_id,
        percent=30,
        blockers="等待权限开通",
        content="已完成仓库初始化与基础 CI",
    )


class Command(BaseCommand):
    help = "Bootstrap collaboration demo data and run quick checks."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--dept-id", type=int, default=None, help="Org 部门ID（绑定 Team 并导入子树成员）")
        parser.add_argument("--team-id", type=int, default=None, help="复用已有 Team ID")
        parser.add_argument("--team-name", type=str, default="Demo Team")
        parser.add_argument("--project-name", type=str, default="Sprint 1 Demo")
        parser.add_argument("--owner", type=int, default=None, help="Owner 用户ID，不传则选首个超级用户")
        parser.add_argument("--assignees", type=str, default="", help="逗号分隔的任务负责人用户ID列表，如 2,3,5")

    def handle(self, *args, **opts):
        dept_id: Optional[int] = opts.get("dept_id")
        team_id: Optional[int] = opts.get("team_id")
        team_name: str = opts.get("team_name")
        project_name: str = opts.get("project_name")
        owner = pick_owner(opts.get("owner"))
        assignees = [int(x) for x in opts.get("assignees", "").split(",") if x.strip().isdigit()]

        self.stdout.write(self.style.MIGRATE_HEADING("[1/5] 创建或复用 Team"))
        team = ensure_team_from_org(owner, dept_id, team_name, team_id)
        self.stdout.write(self.style.SUCCESS(f"Team => id={team.id}, name={team.name}, source={team.source}, source_ref={team.source_ref}"))
        self.stdout.write(self.style.NOTICE(f"Team members: {list(team.members.values_list('user_id', flat=True))[:8]} ..."))

        self.stdout.write(self.style.MIGRATE_HEADING("[2/5] 创建 Project"))
        project = ensure_project(owner, team, project_name)
        self.stdout.write(self.style.SUCCESS(f"Project => id={project.id}, name={project.name}"))

        self.stdout.write(self.style.MIGRATE_HEADING("[3/5] 创建 Tasks"))
        tasks = create_tasks(project, assignees)
        self.stdout.write(self.style.SUCCESS("Tasks => " + ", ".join([f"#{t.id}:{t.title}" for t in tasks])))

        self.stdout.write(self.style.MIGRATE_HEADING("[4/5] 提交一次进度（仅第一个任务）"))
        progress_author = assignees[0] if assignees else None
        pu = submit_one_progress(tasks[0], progress_author)
        if pu:
            self.stdout.write(self.style.SUCCESS(f"ProgressUpdate => id={pu.id}, percent={pu.percent}"))
        else:
            self.stdout.write(self.style.WARNING("未提供 --assignees，跳过进度提交"))

        self.stdout.write(self.style.MIGRATE_HEADING("[5/5] 执行 Celery 任务（同步）"))
        standup = standup_reminder_daily()
        metrics = snapshot_project_metrics()
        self.stdout.write(self.style.HTTP_INFO(f"standup -> {standup}"))
        self.stdout.write(self.style.HTTP_INFO(f"metrics -> {metrics}"))

        base = "/api/collab"
        self.stdout.write(self.style.SQL_TABLE("\n可用 API（带 JWT 调用）："))
        self.stdout.write(f"- 项目概览：GET {base}/projects/{project.id}/overview")
        self.stdout.write(f"- 进度提交：POST {base}/tasks/{tasks[0].id}/progress  {{percent, blockers, content}}")
        self.stdout.write(f"- Team WS：ws://<host>/ws/team/{team.id}/  (ProgressUpdate/会议广播)")
        self.stdout.write("")