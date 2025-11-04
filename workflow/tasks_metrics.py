# workflow/tasks_metrics.py
from celery import shared_task
from django.utils import timezone
from datetime import timedelta
from .models_timeseries import EmployeeDynamicSnapshot
from django.contrib.auth import get_user_model

@shared_task
def materialize_30d_snapshots():
    today = timezone.localdate()
    start = today - timedelta(days=29)
    User = get_user_model()
    for u in User.objects.all():
        # TODO: 依据你的实际表做聚合，例如：
        # daily_count = Daily.objects.filter(user=u, date__range=[start,today]).count()
        # trainings_90d = TrainingLog.objects.filter(user=u, date__gte=today - timedelta(days=89)).count()
        # ……
        snap, _ = EmployeeDynamicSnapshot.objects.update_or_create(
            user=u, window="30d", end_at=today,
            defaults=dict(
                daily_count_30d=0, trainings_90d=0, training_hours_90d=0.0,
                kpi_score=None, workload_hours=None, response_min=None,
                tasks_completed_90d=0, bugs_reported_90d=0,
                customer_satisfaction=None, peer_review_score=None,
                team_collaboration_score=None, late_days_90d=0,
                disciplinary_actions=0, overtime_flag=False,
                has_daily_90d=False, has_training_365d=False,
            )
        )
