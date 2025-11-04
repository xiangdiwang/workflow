# filename: workflow/models_home.py
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError

try:
    # Django 3.1+ 内置 JSONField；更老版本可以 from django.contrib.postgres.fields import JSONField
    from django.db.models import JSONField  # type: ignore
except Exception:  # 兼容
    from django.contrib.postgres.fields import JSONField  # type: ignore


def _now():
    return timezone.now()


class Topic(models.Model):
    name = models.CharField(max_length=100, unique=True)
    sort = models.PositiveIntegerField(default=100)

    def __str__(self):
        return self.name


class NewsSource(models.Model):
    KIND_CHOICES = (
        ("rss", "RSS"),
        ("json", "JSON"),
        ("manual", "Manual"),
    )
    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="manual")
    url = models.URLField(blank=True, null=True)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    enabled = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class NewsItem(models.Model):
    source = models.ForeignKey(NewsSource, null=True, blank=True, on_delete=models.SET_NULL)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=300)
    # 放宽为可空/可空白，避免历史“回填 URL”的迁移丢失或依赖损坏时阻塞 migrate
    image = models.ImageField(upload_to="news/", null=True, blank=True)  # 新增
    image_url = models.URLField(null=True, blank=True)                   # 可选：外链
    url = models.URLField(blank=True, null=True, help_text="新闻原文链接，可空以兼容历史数据/迁移")
    summary = models.TextField(blank=True, default="")
    tags = JSONField(default=list, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["-pinned", "-published_at", "-created_at"]),
        ]
        # 注意：若 url 允许为空，unique_together 只在 url 非空时真正起作用；空值在不同行可重复
        unique_together = (("title", "url"),)

    def __str__(self):
        return self.title


class Goal(models.Model):
    title = models.CharField(max_length=200)
    owner_name = models.CharField(max_length=120, blank=True, default="")
    due = models.DateField(null=True, blank=True)
    progress = models.PositiveIntegerField(default=0)  # 0-100
    visible_roles = JSONField(default=list, blank=True)  # 例：["Admin","Manager"]
    pinned = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class HomeWidget(models.Model):
    """
    首页卡片组件。增强内容：
    - 布局：col_span / row_span
    - 展示：title / subtitle / icon
    - 数据源：data_source / query_params
    - 可见性：沿用 visible_roles（空=全员可见）
    """
    KIND_CHOICES = (
        ("hero_news", "Hero News"),
        ("news_list", "News List"),
        ("kpi_stat", "KPI Stat"),
        ("mini_chart", "Mini Chart"),
        ("goals", "Goals"),
        ("custom_html", "Custom HTML"),
    )
    AREA_CHOICES = (
        ("full", "Full width"),
        ("main", "Main left"),
        ("right", "Right aside"),
    )

    # 基础定位
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    area = models.CharField(max_length=10, choices=AREA_CHOICES, default="main")
    sort = models.IntegerField(default=100)
    enabled = models.BooleanField(default=True)

    # 展示字段（新增）
    title = models.CharField(max_length=120, blank=True, default="")
    subtitle = models.CharField(max_length=240, blank=True, default="")
    icon = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="前端图标键，例如 antd 的 Icon 名或 lucide 名称"
    )

    # 布局字段（新增）
    col_span = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="横向跨越的列数（1~12）"
    )
    row_span = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="纵向跨越的行数（1~12，masonry/grid 可用）"
    )

    # 配置 & 可见性（沿用/兼容）
    config_json = JSONField(default=dict, blank=True)   # 每种 kind 自定义配置
    visible_roles = JSONField(default=list, blank=True) # 空=全员可见

    # 数据源（新增）
    DATA_SOURCE_CHOICES = (
        ("none", "None / Static"),
        ("builtin.kpi_open_requests", "Builtin: KPI - Open Requests"),
        ("builtin.kpi_overdue", "Builtin: KPI - Overdue"),
        ("builtin.kpi_daily_submit_rate", "Builtin: KPI - Daily Submit Rate"),
        ("builtin.news", "Builtin: News"),
        ("builtin.goals", "Builtin: Goals"),
        ("builtin.requests_recent", "Builtin: Recent Requests"),
        ("custom.endpoint", "Custom: REST Endpoint"),
    )
    data_source = models.CharField(
        max_length=64,
        choices=DATA_SOURCE_CHOICES,
        default="none",
        help_text="小部件数据来源"
    )
    query_params = JSONField(
        default=dict,
        blank=True,
        help_text='数据源参数，如 {"limit": 5, "days": 7, "url": "https://..."}'
    )

    # 归属 & 时间
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort", "id"]

    def __str__(self):
        base = self.title or f"{self.kind} #{self.id}"
        return f"{base} ({self.area})"

    # 轻度校验，避免明显配置错误（不强制改变你现有枚举/语义）
    def clean(self):
        # 布局范围
        if not (1 <= self.col_span <= 12):
            raise ValidationError("col_span must be between 1 and 12")
        if not (1 <= self.row_span <= 12):
            raise ValidationError("row_span must be between 1 and 12")

        # 针对 KPI 的数据源约束（可按需放宽/收紧）
        if self.kind == "kpi_stat" and not self.data_source.startswith("builtin.kpi_"):
            raise ValidationError("kpi_stat widgets must use a builtin.kpi_* data_source")

