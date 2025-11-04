# filename: workflow/models_people.py
from __future__ import annotations
from django.db import models
from django.contrib.auth import get_user_model
from django.utils import timezone
from decimal import Decimal

User = get_user_model()

class EducationLevel(models.TextChoices):
    HIGH_SCHOOL = "high_school", "高中/中专"
    ASSOCIATE = "associate", "大专"
    BACHELOR = "bachelor", "本科"
    MASTER = "master", "硕士"
    DOCTOR = "doctor", "博士"
    OTHER = "other", "其他"

class MaritalStatus(models.TextChoices):
    SINGLE = "single", "未婚"
    MARRIED = "married", "已婚"
    DIVORCED = "divorced", "离异"
    WIDOWED = "widowed", "丧偶"

class JobCategory(models.TextChoices):
    TECH = "tech", "技术"
    SALES = "sales", "销售"
    MARKETING = "marketing", "市场"
    OPS = "ops", "运营/行政"
    HR = "hr", "人力"
    FINANCE = "finance", "财务"
    MANAGEMENT = "management", "管理"
    OTHER = "other", "其他"

class JobLevel(models.TextChoices):
    L1 = "L1", "初级"
    L2 = "L2", "中级"
    L3 = "L3", "高级"
    L4 = "L4", "专家"
    L5 = "L5", "总监/负责人"

class SkillTag(models.Model):
    name = models.CharField(max_length=64, unique=True)
    def __str__(self):
        return self.name

class Certification(models.Model):
    name = models.CharField(max_length=128)
    issuer = models.CharField(max_length=128, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    def __str__(self):
        return self.name

class EmployeeProfile(models.Model):
    user = models.OneToOneField(
    User,
    on_delete=models.CASCADE,
    related_name="employee_profile",        # ✅ 改名，避免与 UserProfile.profile 冲突
    related_query_name="employee_profile",  # ✅ 查询用名也改掉
    )

    # 组织冗余（便于统计与筛选）
    department = models.ForeignKey(
        "workflow.Department", on_delete=models.SET_NULL, null=True, blank=True, related_name="employees"
    )
    manager = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="direct_reports"
    )

    # 基础身份属性
    birth_date = models.DateField(null=True, blank=True)  # 年龄可由此计算
    gender = models.CharField(max_length=16, blank=True)  # 可选: male/female/other
    marital_status = models.CharField(max_length=16, choices=MaritalStatus.choices, default=MaritalStatus.SINGLE)
    education_level = models.CharField(max_length=16, choices=EducationLevel.choices, default=EducationLevel.BACHELOR)

    # 家庭/抚养人
    has_children = models.BooleanField(default=False)
    children_count = models.PositiveSmallIntegerField(default=0)
    # 子女年龄不建议用逗号字符串，推荐用 Dependent 表；这里提供一个冗余 JSON 方便报表
    children_ages = models.JSONField(default=list, blank=True)

    # 职务信息
    job_title = models.CharField(max_length=128, blank=True)
    job_category = models.CharField(max_length=32, choices=JobCategory.choices, default=JobCategory.OTHER)
    job_level = models.CharField(max_length=8, choices=JobLevel.choices, default=JobLevel.L1)

    # 任职与经验
    hire_date = models.DateField(null=True, blank=True)
    probation_end = models.DateField(null=True, blank=True)
    total_experience_years = models.DecimalField(max_digits=4, decimal_places=1, default=Decimal("0.0"))  # 工龄(总)

    # 居住与通勤（可选）
    city = models.CharField(max_length=64, blank=True)
    hometown = models.CharField(max_length=64, blank=True)
    commute_minutes = models.PositiveSmallIntegerField(null=True, blank=True)

    # 薪酬等级（区间/等级，避免暴露具体数额）
    salary_band = models.CharField(max_length=32, blank=True)
    bonus_ratio_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)  # 0-100

    # 当前 KPI（快速查询用）；历史放 PerformanceReview
    kpi_score_current = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    # 能力标签
    skills = models.ManyToManyField(SkillTag, blank=True)
    certifications = models.ManyToManyField(Certification, blank=True)

    # 审计
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} Profile"

    @property
    def age(self) -> int | None:
        if not self.birth_date:
            return None
        today = timezone.now().date()
        return today.year - self.birth_date.year - ((today.month, today.day) < (self.birth_date.month, self.birth_date.day))

    @property
    def tenure_years(self) -> float | None:
        if not self.hire_date:
            return None
        days = (timezone.now().date() - self.hire_date).days
        return round(days / 365.0, 2)

class Dependent(models.Model):
    RELATION_CHOICES = (
        ("child", "子女"),
        ("spouse", "配偶"),
        ("parent", "父母"),
        ("other", "其他"),
    )
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="dependents")
    relation = models.CharField(max_length=16, choices=RELATION_CHOICES)
    birth_date = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=128, blank=True)

class LanguageProficiency(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="languages")
    language = models.CharField(max_length=32)   # e.g., English, Japanese
    level = models.CharField(max_length=32)      # e.g., CET-6, JLPT N2, CEFR B2

class JobChangeHistory(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="job_changes")
    from_department = models.ForeignKey("workflow.Department", on_delete=models.SET_NULL, null=True, blank=True, related_name="jobchange_from")
    to_department = models.ForeignKey("workflow.Department", on_delete=models.SET_NULL, null=True, blank=True, related_name="jobchange_to")
    from_title = models.CharField(max_length=128, blank=True)
    to_title = models.CharField(max_length=128, blank=True)
    from_level = models.CharField(max_length=8, blank=True)
    to_level = models.CharField(max_length=8, blank=True)
    changed_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=256, blank=True)

class PerformanceReview(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="reviews")
    period = models.CharField(max_length=16)  # e.g., 2025Q1 / 2025H1 / 2025
    kpi_score = models.DecimalField(max_digits=5, decimal_places=2)
    grade = models.CharField(max_length=16, blank=True)  # A/B/C 等
    reviewer = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="given_reviews")
    comments = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class TrainingRecord(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="trainings")
    title = models.CharField(max_length=128)
    provider = models.CharField(max_length=128, blank=True)
    hours = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    finished_at = models.DateField(null=True, blank=True)

# 可选：派生指标快照（按日/按月）
class EmployeeMetricDaily(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="metric_daily")
    date = models.DateField()
    tasks_assigned = models.IntegerField(default=0)
    tasks_completed = models.IntegerField(default=0)
    avg_response_seconds = models.IntegerField(null=True, blank=True)
    chat_messages = models.IntegerField(default=0)
    approvals_initiated = models.IntegerField(default=0)
    approvals_completed = models.IntegerField(default=0)
    daily_submitted = models.BooleanField(default=False)

    class Meta:
        unique_together = ("profile", "date")

class EmployeeMetricMonthly(models.Model):
    profile = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="metric_monthly")
    year = models.IntegerField()
    month = models.IntegerField()
    attendance_rate_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    overtime_hours = models.DecimalField(max_digits=7, decimal_places=1, null=True, blank=True)
    avg_approval_duration_hours = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)

    class Meta:
        unique_together = ("profile", "year", "month")