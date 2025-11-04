# filename: workflow/services/metrics.py（示例）
from datetime import date, timedelta
from django.db.models import Avg, Count, Q
from .models_people import EmployeeProfile, EmployeeMetricDaily
from .models import Request
from .models_daily import Daily  # 假设存在
from .models_chat import ChatMessage  # 假设存在


def rebuild_daily_metrics(since_days: int = 7):
    start = date.today() - timedelta(days=since_days)
    profiles = EmployeeProfile.objects.select_related("user")
    for p in profiles:
        # 示例：统计近 N 天
        for i in range(since_days + 1):
            d = start + timedelta(days=i)
            tasks_assigned = Request.objects.filter(assignee=p.user, created_at__date=d).count()
            tasks_completed = Request.objects.filter(assignee=p.user, status="done", updated_at__date=d).count()
            chat_messages = ChatMessage.objects.filter(sender=p.user, created_at__date=d).count()
            daily_submitted = Daily.objects.filter(user=p.user, date=d, kind="report").exists()
            # 平均响应时延（示例，需按你现有表结构实现）
            avg_resp = None
            EmployeeMetricDaily.objects.update_or_create(
                profile=p, date=d,
                defaults=dict(
                    tasks_assigned=tasks_assigned,
                    tasks_completed=tasks_completed,
                    chat_messages=chat_messages,
                    daily_submitted=daily_submitted,
                    avg_response_seconds=avg_resp,
                )
            )