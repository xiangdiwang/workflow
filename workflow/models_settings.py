# filename: workflow/models_settings.py
from django.db import models

class BrandConfig(models.Model):
    """
    Global branding & appearance config (singleton).
    后续 Settings API 会把它与 DailyConfig 一起返回/修改。
    """
    # 站点/品牌
    brand_name = models.CharField(max_length=64, default="AuraSync")
    logo_url = models.URLField(blank=True, default="")

    # 主题主色与强调色（可存 #RRGGBB）
    theme_primary = models.CharField(max_length=16, default="#8b5cf6")  # indigo-500
    theme_accent = models.CharField(max_length=16, default="#ec4899")   # pink-500

    # 预留：自定义首页布局/其他外观设置
    extras = models.JSONField(default=dict, blank=True)

    # 单例键，确保只有一条
    singleton_key = models.CharField(max_length=16, default="default", unique=True)

    class Meta:
        verbose_name = "Brand Config"
        verbose_name_plural = "Brand Config"

    def __str__(self):
        return f"BrandConfig(name={self.brand_name})"

    @classmethod
    def get_active(cls) -> "BrandConfig":
        obj, _ = cls.objects.get_or_create(singleton_key="default")
        return obj

