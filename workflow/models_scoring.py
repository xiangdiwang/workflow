# filename: workflow/models_scoring.py
from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()

# 只读视图：一人一行特征（与 vw_employee_features 对齐）
class EmployeeFeatureView(models.Model):
    class Meta:
        managed = False                      # 关键：不生成迁移
        db_table = "vw_employee_features"    # 你的 SQL 视图名

    user_id = models.IntegerField(primary_key=True)

    # 敏感列
    gender = models.CharField(max_length=16, null=True)
    marital_status = models.CharField(max_length=16, null=True)
    has_children = models.BooleanField(default=False)

    # 数值列
    kpi_recent = models.FloatField(null=True)
    task_done_rate_30d = models.FloatField(null=True)
    resp_speed_30d_inv = models.FloatField(null=True)
    daily_submit_rate_30d = models.FloatField(null=True)
    training_hours_180d = models.FloatField(null=True)
    tenure_years = models.FloatField(null=True)

    # 类别列
    job_category = models.CharField(max_length=32, null=True)
    job_level = models.CharField(max_length=8, null=True)
    department = models.CharField(max_length=64, null=True)

    def __str__(self):
        return f"Features(user_id={self.user_id})"


# 审计表：有迁移、入库
class ScoringAudit(models.Model):
    employee = models.ForeignKey(User, on_delete=models.CASCADE, related_name="score_audits")
    requester = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="score_requests")
    model_version = models.CharField(max_length=64)
    used_sensitive = models.BooleanField(default=True)
    sensitive_snapshot = models.JSONField(default=dict, blank=True)
    score = models.FloatField()
    risk_band = models.CharField(max_length=16)
    metrics = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["employee", "created_at"])]

    def __str__(self):
        return f"Audit(emp={self.employee_id}, score={self.score}, v={self.model_version})"

class ModelStatusProxy(ScoringAudit):
    class Meta:
        proxy = True
        verbose_name = "Model Status"
        verbose_name_plural = "Model Status"

# === 跑批实体：一个批次一次记录 ===
class ScoreRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        DONE    = "done",    "Done"
        FAILED  = "failed",  "Failed"
        CANCEL  = "cancel",  "Cancelled"

    created_by   = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="score_runs")
    team_id      = models.IntegerField(null=True, blank=True)   # 可选：按团队跑
    note         = models.CharField(max_length=255, blank=True, default="")
    params       = models.JSONField(default=dict, blank=True)   # window, weights, user_ids...
    status       = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    started_at   = models.DateTimeField(null=True, blank=True)
    finished_at  = models.DateTimeField(null=True, blank=True)

    total        = models.IntegerField(default=0)
    processed    = models.IntegerField(default=0)
    success      = models.IntegerField(default=0)
    failed       = models.IntegerField(default=0)

    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"ScoreRun#{self.id}({self.status})"

    @property
    def progress(self):
        return 0 if self.total <= 0 else round(100.0 * self.processed / self.total, 2)


# === 明细：每个用户一条 ===
class ScoringLog(models.Model):
    run         = models.ForeignKey(ScoreRun, on_delete=models.CASCADE, related_name="logs")
    user        = models.ForeignKey(User, on_delete=models.CASCADE)
    window      = models.IntegerField(default=30)  # 天数窗口
    features    = models.JSONField(default=dict, blank=True)    # 参与计算的特征快照
    weights     = models.JSONField(default=dict, blank=True)
    score       = models.FloatField(null=True, blank=True)
    label       = models.CharField(max_length=32, blank=True, default="kpi")  # 可扩展
    error       = models.TextField(blank=True, default="")
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["run", "user"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def __str__(self):
        return f"ScoringLog(run={self.run_id}, user={self.user_id}, score={self.score})"