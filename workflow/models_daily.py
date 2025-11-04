from django.db import models
from django.conf import settings
from django.utils import timezone


class DailyStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class DailyPlan(models.Model):
    """
    早报：同一用户同一日期唯一一条
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="daily_plans")
    date = models.DateField(db_index=True)
    content = models.TextField(blank=True, default="")
    status = models.CharField(max_length=16, choices=DailyStatus.choices, default=DailyStatus.DRAFT, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("user", "date")]
        indexes = [
            models.Index(fields=["user", "date"], name="dailyplan_user_date_idx"),
        ]

    def __str__(self):
        return f"DailyPlan({self.user_id}, {self.date}, {self.status})"


class DailyReport(models.Model):
    """
    晚报：同一用户同一日期唯一一条
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="daily_reports")
    date = models.DateField(db_index=True)
    content = models.TextField(blank=True, default="")
    is_qualified = models.BooleanField(default=False)
    score = models.PositiveSmallIntegerField(null=True, blank=True)  # 0-100，可选
    status = models.CharField(max_length=16, choices=DailyStatus.choices, default=DailyStatus.DRAFT, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("user", "date")]
        indexes = [
            models.Index(fields=["user", "date"], name="dailyreport_user_date_idx"),
        ]

    def __str__(self):
        return f"DailyReport({self.user_id}, {self.date}, {self.status})"


class DailyConfig(models.Model):
    """
    Daily 截止时间/配置（全局唯一）
    """
    plan_cutoff = models.TimeField(default="11:00")
    report_cutoff = models.TimeField(default="22:00")
    allow_backfill = models.BooleanField(default=False)   # 是否允许补交历史
    admin_override = models.BooleanField(default=True)    # 管理员是否可忽略截点

    singleton_key = models.CharField(max_length=16, default="default", unique=True)

    @classmethod
    def get_active(cls):
        """获取或创建唯一配置"""
        return cls.objects.get_or_create(singleton_key="default")[0]

    def __str__(self):
        return f"DailyConfig(plan_cutoff={self.plan_cutoff}, report_cutoff={self.report_cutoff}, backfill={self.allow_backfill}, admin_override={self.admin_override})"



