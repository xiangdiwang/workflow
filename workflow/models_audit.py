# filename: workflow/models_audit.py
from django.conf import settings
from django.db import models

class ModelAudit(models.Model):
    """记录模型晋级/回滚等关键操作"""
    model_version = models.CharField(max_length=128)  # 例如 run_018_...
    promoter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    summary = models.JSONField(default=dict)  # 评估摘要、阈值、公平性指标等
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Model Audit"
        verbose_name_plural = "Model Audit"
        ordering = ("-created_at",)
