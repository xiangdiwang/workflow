# workflow/views_ai_daily.py
from datetime import date
from django.apps import apps
from django.utils import timezone as tz
from django.core.cache import cache
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

def _get_model(app_label, name):
    try:
        return apps.get_model(app_label, name)
    except Exception:
        return None

def _today_or(s):
    if s:
        try:
            return date.fromisoformat(s)
        except Exception:
            pass
    return tz.localdate()

def _rate_ok(user_id: int, limit_per_min: int = 20) -> bool:
    key = f"ai_daily_rl:{user_id}:{tz.now().strftime('%Y%m%d%H%M')}"
    try:
        val = cache.incr(key)
    except ValueError:
        cache.set(key, 1, 60)
        val = 1
    return val <= limit_per_min

class DailyDraftView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _rate_ok(request.user.id):
            return Response({"detail": "Rate limit exceeded"}, status=429)

        body = request.data or {}
        text = (body.get("text") or "").strip()
        team_id = body.get("team")
        project_id = body.get("project")
        the_day = _today_or(body.get("date"))

        ProgressUpdate = _get_model("workflow", "ProgressUpdate")
        Task = _get_model("workflow", "Task")
        Meeting = _get_model("workflow", "Meeting")

        # ---- Gather progress updates
        updates = []
        if ProgressUpdate:
            qs = ProgressUpdate.objects.filter(created_at__date=the_day)
            if hasattr(ProgressUpdate, "author"):
                qs = qs.filter(author=request.user)
            if team_id and hasattr(ProgressUpdate, "team_id"):
                qs = qs.filter(team_id=team_id)
            if project_id and hasattr(ProgressUpdate, "project_id"):
                qs = qs.filter(project_id=project_id)
            for u in qs.order_by("created_at")[:500]:
                content = getattr(u, "content", None) or getattr(u, "text", None) or ""
                task_title = ""
                if hasattr(u, "task") and getattr(u, "task_id", None):
                    try:
                        t = u.task
                        task_title = getattr(t, "title", "") or getattr(t, "name", "") or ""
                    except Exception:
                        pass
                updates.append({
                    "task": task_title,
                    "content": content,
                    "blocked": bool(getattr(u, "blocked", False)),
                })

        # ---- Done / Blocked
        done_tasks, blocked_tasks = [], []
        if Task:
            tq = Task.objects.all()
            if hasattr(Task, "assignee_id"):
                tq = tq.filter(assignee_id=request.user.id)
            elif hasattr(Task, "owner_id"):
                tq = tq.filter(owner_id=request.user.id)
            if team_id and hasattr(Task, "team_id"):
                tq = tq.filter(team_id=team_id)
            if project_id and hasattr(Task, "project_id"):
                tq = tq.filter(project_id=project_id)
            for t in tq[:500]:
                status_val = (getattr(t, "status", "") or "").lower()
                title = getattr(t, "title", None) or getattr(t, "name", None) or f"Task#{t.id}"
                if status_val in ("done", "completed", "closed"):
                    done_tasks.append(title)
                if status_val in ("blocked", "stalled"):
                    blocked_tasks.append(title)

        # ---- Meetings
        meetings = []
        if Meeting:
            mq = Meeting.objects.filter(start_time__date=the_day) if hasattr(Meeting, "start_time") else Meeting.objects.all()
            if team_id and hasattr(Meeting, "team_id"):
                mq = mq.filter(team_id=team_id)
            if project_id and hasattr(Meeting, "project_id"):
                mq = mq.filter(project_id=project_id)
            for m in mq[:100]:
                title = getattr(m, "title", "") or getattr(m, "topic", "") or f"Meeting#{m.id}"
                notes = getattr(m, "notes", "") or getattr(m, "note", "") or ""
                ai_summ = getattr(m, "ai_summary", "") or getattr(m, "summary", "") or ""
                meetings.append({"title": title, "summary": ai_summ or notes})

        # ---- Build draft (rule-based; can be swapped to LLM later)
        lines = [f"# Daily Report — {the_day.isoformat()}", ""]
        lines.append(text or "Below is my work summary for the day.")
        lines.append("")

        if done_tasks:
            lines.append("## ✅ Completed")
            lines += [f"- {t}" for t in done_tasks[:20]]
            lines.append("")

        inprog = [u for u in updates if not u["blocked"]]
        if inprog:
            lines.append("## 🔄 In Progress / Updates")
            for u in inprog[:30]:
                task_prefix = f"**{u['task']}**: " if u["task"] else ""
                # 先计算，避免在 f-string 表达式中出现反斜杠
                sanitized = (u["content"] or "").strip().replace("\n", " ")
                lines.append(f"- {task_prefix}{sanitized}")
            lines.append("")

        blockers = [u for u in updates if u["blocked"]] + [{"task": t, "content": ""} for t in blocked_tasks]
        if blockers:
            lines.append("## ⛔ Blockers")
            for b in blockers[:20]:
                task_prefix = f"**{b.get('task','')}**: " if b.get("task") else ""
                sanitized = (b.get("content") or "Blocked").strip().replace("\n", " ")
                lines.append(f"- {task_prefix}{sanitized}")
            lines.append("")

        if meetings:
            lines.append("## 📝 Meetings")
            for m in meetings[:10]:
                if m["summary"]:
                    sanitized = m["summary"].strip().replace("\n", " ")
                    lines.append(f"- **{m['title']}** — {sanitized}")
                else:
                    lines.append(f"- **{m['title']}**")
            lines.append("")

        lines.append("## 📌 Next Steps")
        lines += [
            "- [ ] Continue priority tasks",
            "- [ ] Resolve blockers with stakeholders",
            "- [ ] Prepare for upcoming meetings",
            "",
        ]
        return Response({"draft": "\n".join(lines)}, status=status.HTTP_200_OK)

