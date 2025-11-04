from django.conf import settings
from django.db import models

class EmployeeFeaturesLatest(models.Model):
    """物化的“一人一行”特征表：静态画像 + 最近30天动态 + 常用派生特征"""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="features_latest")

    # —— 静态核心列（与现有 EmployeeStaticProfile 对齐） ——
    gender = models.CharField(max_length=16, blank=True, default="Other")
    marital_status = models.CharField(max_length=16, blank=True, default="Single")
    is_local = models.BooleanField(default=True)
    region = models.CharField(max_length=64, blank=True, default="LocalCity")
    department = models.CharField(max_length=32, blank=True, default="Engineering")
    job_level = models.CharField(max_length=16, blank=True, default="IC")

    education_level = models.CharField(max_length=32, blank=True, default="Bachelor")
    study_mode = models.CharField(max_length=16, blank=True, default="FullTime")
    school_country = models.CharField(max_length=8, blank=True, default="NA")
    cn_tier = models.CharField(max_length=8, blank=True, default="Other")
    usnews_bucket = models.CharField(max_length=16, blank=True, default="NA")

    # —— 最近30d动态核心列（与 EmployeeDynamicSnapshot(window=30d) 对齐） ——
    end_at = models.DateField(null=True, blank=True)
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
    sick_days_90d = models.IntegerField(default=0)
    overtime_flag = models.BooleanField(default=False)
    has_daily_90d = models.BooleanField(default=False)
    has_training_365d = models.BooleanField(default=False)

    # —— 派生特征 ——
    tenure_years = models.FloatField(default=0.0)
    education_quality_score = models.FloatField(default=1.0)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Employee Features (Latest)"
        verbose_name_plural = "Employee Features (Latest)"
        indexes = [
            models.Index(fields=["user"]),
            models.Index(fields=["department", "job_level"]),
            models.Index(fields=["region"]),
        ]

class DeptMetricsDaily(models.Model):
    """每天按部门落一份聚合统计，供前端直接读取"""
    dept = models.CharField(max_length=64)
    dt = models.DateField()
    stats = models.JSONField(default=dict)  # 例如 {"n":12,"kpi_mean":0.63,"workload_mean":7.1}

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Department Metrics (Daily)"
        verbose_name_plural = "Department Metrics (Daily)"
        unique_together = ("dept", "dt")
        indexes = [models.Index(fields=["dept", "dt"])]
