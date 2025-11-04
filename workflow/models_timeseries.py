from django.conf import settings
from django.db import models

class EmployeeDynamicSnapshot(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dynamic_snapshots")
    # 统计窗口与周期
    window = models.CharField(max_length=16, default="30d")   # e.g., 7d/30d/90d
    end_at = models.DateField()                               # 统计期末日（含）

    # —— 工作/绩效类（动态） ——
    kpi_score = models.FloatField(null=True, blank=True)
    workload_hours = models.FloatField(null=True, blank=True)
    response_min = models.FloatField(null=True, blank=True)

    daily_count_30d = models.IntegerField(default=0)
    trainings_90d = models.IntegerField(default=0)
    training_hours_90d = models.FloatField(default=0.0)

    tasks_completed_90d = models.IntegerField(default=0)
    bugs_reported_90d = models.IntegerField(default=0)

    customer_satisfaction = models.FloatField(null=True, blank=True)
    peer_review_score = models.FloatField(null=True, blank=True)
    team_collaboration_score = models.FloatField(null=True, blank=True)

    late_days_90d = models.IntegerField(default=0)
    disciplinary_actions = models.IntegerField(default=0)

    overtime_flag = models.BooleanField(default=False)
    has_daily_90d = models.BooleanField(default=False)
    has_training_365d = models.BooleanField(default=False)

    # —— 出勤/健康动态（模型里有这些特征时也能对齐） ——
    sick_days_90d = models.IntegerField(default=0)
    tenure_years = models.FloatField(default=0.0)  # 可由 hire_date 计算回填

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "window", "end_at")
        indexes = [
            models.Index(fields=["user", "end_at", "window"]),
            models.Index(fields=["window", "end_at"]),
        ]
        verbose_name = "Employee Snapshot (Dynamic)"
        verbose_name_plural = "Employee Snapshots (Dynamic)"

    def __str__(self):
        return f"Snapshot<{self.user}-{self.window}@{self.end_at}>"
