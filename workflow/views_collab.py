from datetime import date, timedelta

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, FieldError
from django.db import models, transaction
from django.db.models import Count
from django.utils import timezone

from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from django.contrib.auth import get_user_model

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from .models_collab import Team, TeamMember, Project, Task, ProgressUpdate, Meeting
from .serializers_collab import (
    TeamSerializer, TeamMemberSerializer, TeamMemberLiteSerializer,
    ProjectSerializer, TaskSerializer, ProgressUpdateCreateSerializer, MeetingSerializer,
)
from .permissions_collab import IsTeamMember
from django.db.models import DateField, DateTimeField

# =========================
# Helpers
# =========================

def _can_manage_team(team: Team, user) -> bool:
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    return TeamMember.objects.filter(team=team, user=user, role__in=["owner", "admin"]).exists()

def _team_id_of_task(task) -> int | None:
    try:
        if hasattr(task, "project") and getattr(task.project, "team_id", None):
            return task.project.team_id
        return getattr(task, "team_id", None)
    except Exception:
        return None

def _ws_group(team_id: int) -> str:
    return f"team.{team_id}"

# =========================
# Team / Project / Task / Meeting
# =========================

class TeamViewSet(viewsets.ModelViewSet):
    queryset = Team.objects.all()
    serializer_class = TeamSerializer
    permission_classes = [IsAuthenticated]

    @action(detail=True, methods=["get", "post"], url_path="members")
    def members(self, request, pk=None):
        team = self.get_object()

        if request.method.lower() == "get":
            qs = TeamMember.objects.filter(team=team).select_related("user")
            return Response(TeamMemberLiteSerializer(qs, many=True).data)

        if not _can_manage_team(team, request.user):
            return Response({"detail": "forbidden"}, status=status.HTTP_403_FORBIDDEN)

        user_id = request.data.get("user")
        role = request.data.get("role", "member")
        if not user_id:
            return Response({"detail": "user is required"}, status=status.HTTP_400_BAD_REQUEST)

        User = get_user_model()
        try:
            u = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response({"detail": "user not found"}, status=status.HTTP_404_NOT_FOUND)

        tm, created = TeamMember.objects.get_or_create(team=team, user=u, defaults={"role": role})
        if not created and role:
            tm.role = role
            tm.save(update_fields=["role"])
        data = TeamMemberLiteSerializer(tm).data
        return Response(data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=["delete"], url_path=r"members/(?P<member_id>\d+)")
    def remove_member(self, request, pk=None, member_id=None):
        team = self.get_object()
        if not _can_manage_team(team, request.user):
            return Response({"detail": "forbidden"}, status=status.HTTP_403_FORBIDDEN)
        deleted, _ = TeamMember.objects.filter(team=team, id=member_id).delete()
        if not deleted:
            return Response({"detail": "not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True})

    @action(detail=True, methods=["get"], url_path="projects")
    def projects(self, request, pk=None):
        qs = Project.objects.filter(team_id=pk).order_by("-id")
        page = self.paginate_queryset(qs)
        ser = ProjectSerializer(page if page is not None else qs, many=True, context={"request": request})
        if page is not None:
            return self.get_paginated_response(ser.data)
        return Response(ser.data)

class ProjectViewSet(viewsets.ModelViewSet):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    permission_classes = [IsAuthenticated, IsTeamMember]

class TaskViewSet(viewsets.ModelViewSet):
    queryset = Task.objects.all()
    serializer_class = TaskSerializer
    permission_classes = [IsAuthenticated, IsTeamMember]

    def _can_update_task(self, user, task) -> bool:
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True
        if getattr(task, "created_by_id", None) == user.id:
            return True
        try:
            if task.assignees.filter(id=user.id).exists():
                return True
        except Exception:
            pass
        team_id = None
        try:
            if hasattr(task, "project") and getattr(task.project, "team_id", None):
                team_id = task.project.team_id
            elif getattr(task, "team_id", None):
                team_id = task.team_id
        except Exception:
            team_id = None
        if team_id:
            return TeamMember.objects.filter(team_id=team_id, user_id=user.id).exists()
        return False

    def update(self, request, *args, **kwargs):
        task = self.get_object()
        if not self._can_update_task(request.user, task):
            raise PermissionDenied("Only team members / assignees / creator / staff can modify the task.")
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        task = self.get_object()
        if not self._can_update_task(request.user, task):
            raise PermissionDenied("Only team members / assignees / creator / staff can modify the task.")
        return super().partial_update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="progress")
    def progress(self, request, pk=None):
        """任务进度上报：percent / blockers / content —— 并广播 WS 事件"""
        task = self.get_object()
        if not self._can_update_task(request.user, task):
            raise PermissionDenied("Only team members / assignees / creator / staff can update progress.")

        def pick(d, *keys, default=None):
            for k in keys:
                if k in d and d.get(k) not in (None, ""):
                    return d.get(k)
            return default

        percent = pick(request.data, "progress_pct", "progress", "percent", default=0)
        try:
            percent = int(float(percent))
        except Exception:
            percent = 0
        percent = max(0, min(100, percent))

        payload = {
            "task": task.id,
            "author": request.user.id,
            "percent": percent,
            "blockers": pick(request.data, "blocked_reason", "blockers", default="") or "",
            "content": pick(request.data, "content", "text", "note", default="") or "",
        }
        ser = ProgressUpdateCreateSerializer(data=payload)
        ser.is_valid(raise_exception=True)
        obj = ser.save()

        try:
            update_fields = []
            if hasattr(task, "progress_pct"):
                task.progress_pct = percent
                update_fields.append("progress_pct")
            if hasattr(task, "percent"):
                task.percent = percent
                update_fields.append("percent")
            if update_fields:
                task.save(update_fields=update_fields)
        except Exception:
            pass

        try:
            team_id = _team_id_of_task(task)
            if team_id:
                ch = get_channel_layer()
                async_to_sync(ch.group_send)(_ws_group(team_id), {
                    "type": "progress.update",
                    "payload": {
                        "task_id": task.id,
                        "team_id": team_id,
                        "project_id": getattr(task.project, "id", None),
                        "author_id": request.user.id,
                        "percent": percent,
                        "content": payload["content"],
                        "blockers": payload["blockers"],
                        "action": "progress",
                        "ts": timezone.now().isoformat(),
                    },
                })
        except Exception:
            pass

        return Response({"ok": True, "progress": ProgressUpdateCreateSerializer(obj).data})

class MeetingViewSet(viewsets.ModelViewSet):
    queryset = Meeting.objects.all()
    serializer_class = MeetingSerializer
    permission_classes = [IsAuthenticated, IsTeamMember]

    def get_queryset(self):
        qs = super().get_queryset()
        team = self.request.query_params.get("team") or self.request.query_params.get("team_id")
        project = self.request.query_params.get("project") or self.request.query_params.get("project_id")
        if team:
            qs = qs.filter(team_id=team)
        if project:
            qs = qs.filter(project_id=project)
        return qs

    def _can_update_meeting(self, user, meeting) -> bool:
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True
        return TeamMember.objects.filter(team_id=meeting.team_id, user_id=user.id).exists()

    def _after_meeting_saved_broadcast(self, meeting, old_end_at=None):
        try:
            ch = get_channel_layer()
            action = "updated"
            if old_end_at in (None, "") and getattr(meeting, "end_at", None):
                action = "ended"
            async_to_sync(ch.group_send)(_ws_group(int(meeting.team_id)), {
                "type": "meeting.event",
                "payload": {
                    "action": action,
                    "id": meeting.id,
                    "team_id": int(meeting.team_id),
                    "project_id": getattr(meeting.project, "id", None),
                    "title": meeting.title,
                    "start_at": meeting.start_at.isoformat() if meeting.start_at else None,
                    "end_at": meeting.end_at.isoformat() if meeting.end_at else None,
                    "room_slug": meeting.room_slug,
                },
            })
        except Exception:
            pass

    def update(self, request, *args, **kwargs):
        meeting = self.get_object()
        if not self._can_update_meeting(request.user, meeting):
            raise PermissionDenied("Only team members or staff can modify the meeting.")
        old_end = getattr(meeting, "end_at", None)
        resp = super().update(request, *args, **kwargs)
        meeting.refresh_from_db()
        self._after_meeting_saved_broadcast(meeting, old_end_at=old_end)
        return resp

    def partial_update(self, request, *args, **kwargs):
        meeting = self.get_object()
        if not self._can_update_meeting(request.user, meeting):
            raise PermissionDenied("Only team members or staff can modify the meeting.")
        old_end = getattr(meeting, "end_at", None)
        resp = super().partial_update(request, *args, **kwargs)
        meeting.refresh_from_db()
        self._after_meeting_saved_broadcast(meeting, old_end_at=old_end)
        return resp

    def create(self, request, *args, **kwargs):
        data = request.data.copy()
        team_id = data.get("team") or data.get("team_id")
        if not team_id:
            return Response({"detail": "team is required"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            from uuid import uuid7 as _uuid
        except Exception:
            from uuid import uuid4 as _uuid

        slug = f"team-{team_id}-{_uuid().hex[:10]}"
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(room_slug=slug)

        try:
            ch = get_channel_layer()
            async_to_sync(ch.group_send)(_ws_group(int(team_id)), {
                "type": "meeting.event",
                "payload": {
                    "action": "created",
                    "id": obj.id,
                    "team_id": int(team_id),
                    "project_id": getattr(obj.project, "id", None),
                    "title": obj.title,
                    "start_at": obj.start_at.isoformat() if obj.start_at else None,
                    "end_at": obj.end_at.isoformat() if obj.end_at else None,
                    "room_slug": obj.room_slug,
                },
            })
        except Exception:
            pass

        headers = self.get_success_headers(serializer.data)
        out = MeetingSerializer(obj, context={"request": request}).data
        return Response(out, status=status.HTTP_201_CREATED, headers=headers)

    @action(detail=True, methods=["post", "patch"], url_path="notes")
    def notes(self, request, pk=None):
        meeting = self.get_object()
        if not self._can_update_meeting(request.user, meeting):
            raise PermissionDenied("Only team members or staff can modify the meeting.")
        meeting.notes = request.data.get("notes", meeting.notes or "")
        meeting.save(update_fields=["notes"])
        return Response({"ok": True, "id": meeting.id, "notes": meeting.notes})

# =========================
# Overview / Standup
# =========================

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def project_overview(request, project_id: int | None = None, pk: int | None = None):
    """同时兼容 /projects/<project_id>/overview/ 与 /projects/<pk>/overview/"""
    project_id = project_id or pk

    from django.shortcuts import get_object_or_404
    from collections import Counter
    import re

    project = get_object_or_404(Project, id=project_id)

    today = date.today()
    start = today - timedelta(days=14)
    try:
        if getattr(project, "start_at", None):
            start = max(project.start_at, start)
    except Exception:
        pass
    days = (today - start).days + 1

    base = Task.objects.filter(project=project)
    todo = base.filter(status="todo").count()
    doing = base.filter(status="doing").count()
    done = base.filter(status="done").count()
    blocked = base.filter(status="blocked").count()

    total_now = todo + doing + blocked + done
    remaining_now = total_now - done

    burndown = [{"date": (start + timedelta(days=i)).isoformat(), "remaining": remaining_now} for i in range(days)]
    cfd = [{"date": today.isoformat(), "todo": todo, "doing": doing + blocked, "done": done}]

    since = timezone.now() - timedelta(days=7)
    updates = ProgressUpdate.objects.filter(task__project=project, created_at__gte=since)
    active_users = updates.values("author").distinct().count() or 1
    update_rate = updates.count() / active_users

    try:
        progress_sum = base.filter(progress_pct__gt=0).aggregate(s=models.Sum("progress_pct"))["s"] or 0
        progress_rate = (progress_sum / max(base.count(), 1)) / 100.0
    except Exception:
        progress_rate = 0.0

    def _split_items(s: str):
        return [p.strip() for p in re.split(r"[,\n;/|，、；]+", s or "") if p and p.strip()]

    def _ascii_only(s: str) -> str:
        t = re.sub(r"[^\x00-\x7F]+", "", s or "").strip()
        return t or "Blocked item"

    sev_high = re.compile(r"(?i)\b(prod|outage|p0|p1|blocker|deadline|security|data\s*loss)\b")
    sev_med  = re.compile(r"(?i)\b(wait|approval|review|dependency|qa|env|spec)\b")
    def _classify(text: str) -> str:
        if sev_high.search(text): return "High"
        if sev_med.search(text):  return "Medium"
        return "Low"

    pieces = []
    for raw in updates.exclude(blockers="").values_list("blockers", flat=True):
        pieces.extend(_split_items(raw))
    from collections import Counter
    counter = Counter(_ascii_only(x) for x in pieces if _ascii_only(x))
    top_blockers = [{"text": t, "count": n, "severity": _classify(t)} for t, n in counter.most_common(5)]

    since_30d = timezone.now() - timedelta(days=30)
    notes_qs = Meeting.objects.filter(project_id=project.id).exclude(notes="").order_by("-id")
    if hasattr(Meeting, "created_at"):
        notes_qs = notes_qs.filter(created_at__gte=since_30d)
    recent_notes = []
    for m in notes_qs[:5]:
        first_line = _ascii_only((m.notes or "").splitlines()[0] if m.notes else "")
        recent_notes.append({"id": m.id, "text": first_line or "Note"})

    if hasattr(Meeting, "start_at"):
        meetings_total = Meeting.objects.filter(project_id=project.id, start_at__gte=since_30d).count()
    else:
        meetings_total = Meeting.objects.filter(project_id=project.id).count()
    meetings_with_notes = notes_qs.count()
    meeting_participation = float(meetings_with_notes) / meetings_total if meetings_total else 0.0
    meeting_participation = round(min(1.0, meeting_participation), 2)

    return Response({
        "burndown": burndown,
        "cfd": cfd,
        "progress_rate": round(progress_rate, 2),
        "update_rate": round(update_rate, 2),
        "top_blockers": top_blockers,
        "recent_notes": recent_notes,
        "meeting_participation": meeting_participation,
    })

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def team_standup_today(request, team_id: int):
    from django.db.models import Max

    today = timezone.now().date()
    members = TeamMember.objects.filter(team_id=team_id).values_list("user", flat=True)
    latest = (
        ProgressUpdate.objects.filter(task__project__team_id=team_id, created_at__date=today)
        .values("author").annotate(last=Max("created_at"))
    )
    done_users = {row["author"] for row in latest}
    missing_ids = [u for u in list(members) if u not in done_users]

    User = get_user_model()
    missing = User.objects.filter(id__in=missing_ids)

    return Response({
        "missing": [{"id": u.id, "username": getattr(u, "username", str(u))} for u in missing],
        "count_missing": missing.count(),
    })

# =========================
# Snapshots
# =========================

def _has_field(model, name: str) -> bool:
    try:
        model._meta.get_field(name)
        return True
    except FieldDoesNotExist:
        return False

def _best_date_field(model):
    for n in ["date", "snapshot_date", "day", "for_date", "created_at"]:
        try:
            model._meta.get_field(n)
            return n
        except FieldDoesNotExist:
            continue
    return None

def _map_status(s: str) -> str:
    s = (s or "").strip().lower()
    if not s:
        return "todo"
    if "done" in s or "closed" in s or "resolved" in s or "完成" in s:
        return "done"
    if "block" in s or "阻塞" in s:
        return "blocked"
    if "doing" in s or "in progress" in s or "in_progress" in s or "进行" in s:
        return "doing"
    return "todo"

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def project_metric_snapshots(request, project_id: int | None = None, pk: int | None = None):
    """
    GET  /api/collab/projects/<pk>/metrics?days=30
    GET  /api/collab/snapshots?project_id=<id>&days=30
    —— 返回【数组】以便前端直接渲染
    """
    Snapshot = apps.get_model("workflow", "ProjectMetricSnapshot")
    pid = project_id or pk or request.GET.get("project_id") or request.GET.get("project")
    if not pid:
        return Response([], status=200)

    qs = Snapshot.objects.all()

    # 过滤 project / team
    if _has_field(Snapshot, "project_id"):
        qs = qs.filter(project_id=pid)
    elif _has_field(Snapshot, "project"):
        qs = qs.filter(project=pid)

    tid = request.GET.get("team_id") or request.GET.get("team")
    if tid:
        if _has_field(Snapshot, "team_id"):
            qs = qs.filter(team_id=tid)
        elif _has_field(Snapshot, "team"):
            qs = qs.filter(team=tid)

    # 日期范围
    date_field = _best_date_field(Snapshot)
    if date_field:
        try:
            days = int(request.GET.get("days", 30))
            days = max(1, min(days, 180))
        except Exception:
            days = 30
        end_date = timezone.localdate()
        start_date = end_date - timedelta(days=days - 1)

        df = Snapshot._meta.get_field(date_field)
        if isinstance(df, DateTimeField):
            qs = qs.filter(**{f"{date_field}__date__range": (start_date, end_date)})
        elif isinstance(df, DateField):
            qs = qs.filter(**{f"{date_field}__range": (start_date, end_date)})
        else:
            qs = qs.filter(**{f"{date_field}__range": (start_date, end_date)})

        try:
            qs = qs.order_by(date_field)
        except Exception:
            pass

    def pick(obj, *names, default=0):
        for n in names:
            if hasattr(obj, n):
                return getattr(obj, n)
        return default

    out = []
    for s in qs:
        out.append({
            "date": str(pick(s, "date", "snapshot_date", "day", "for_date", "created_at", default="")),
            "todo": int(pick(s, "todo", "to_do", "backlog", "open", default=0)),
            "doing": int(pick(s, "doing", "in_progress", "wip", default=0)),
            "done": int(pick(s, "done", "closed", "completed", default=0)),
            "blocked": int(pick(s, "blocked", "blockers", default=0)),
        })
    return Response(out, status=200)

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def project_metric_snapshots_ping(request, project_id: int | None = None, pk: int | None = None):
    """
    GET/POST /api/collab/projects/<pk>/metrics/ping
    —— 统计当前项目任务状态并写入今日快照（幂等）
    """
    Snapshot = apps.get_model("workflow", "ProjectMetricSnapshot")
    pid = project_id or pk or request.GET.get("project_id") or request.POST.get("project_id")
    if not pid:
        return Response({"detail": "project_id required"}, status=400)

    # 统计任务状态
    todo = doing = blocked = done = 0
    for st in Task.objects.filter(project_id=pid).values_list("status", flat=True):
        m = _map_status(st)
        if m == "todo":    todo += 1
        elif m == "doing": doing += 1
        elif m == "blocked": blocked += 1
        else: done += 1

    today = timezone.localdate()
    # 组装查询键：优先 (project_id, date)
    where = {}
    if _has_field(Snapshot, "project_id"):
        where["project_id"] = pid
    elif _has_field(Snapshot, "project"):
        where["project"] = pid
    if _has_field(Snapshot, "date"):
        where["date"] = today
    elif _has_field(Snapshot, "snapshot_date"):
        where["snapshot_date"] = today
    elif _has_field(Snapshot, "day"):
        where["day"] = today
    elif _has_field(Snapshot, "for_date"):
        where["for_date"] = today
    elif _has_field(Snapshot, "created_at"):
        where["created_at"] = today

    defaults = dict(todo=todo, doing=doing, blocked=blocked, done=done)
    with transaction.atomic():
        Snapshot.objects.update_or_create(**where, defaults=defaults)

    return Response({
        "ok": True, "project_id": int(pid), "date": today.isoformat(),
        "todo": todo, "doing": doing, "blocked": blocked, "done": done,
    }, status=200)




