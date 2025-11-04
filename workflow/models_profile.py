from django.conf import settings
from django.db import models

class EmployeeStaticProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="static_profile"
    )

    # —— 基本属性（相对稳定） ——
    gender = models.CharField(max_length=16, choices=[("Male","Male"),("Female","Female"),("Other","Other")], blank=True)
    marital_status = models.CharField(max_length=16, blank=True, default="Single")
    parental_status = models.IntegerField(default=0)         # 是否有小孩/家属（0/1）
    num_dependents = models.IntegerField(default=0)          # 赡养人口
    caregiver_status = models.IntegerField(default=0)        # 照护责任（0/1）
    avatar = models.ImageField(upload_to="avatars/%Y/%m/", null=True, blank=True)  # 新增
    
    native_language = models.CharField(max_length=32, blank=True, default="Other")
    race = models.CharField(max_length=32, blank=True, default="Other")
    ethnicity = models.CharField(max_length=32, blank=True, default="Other")
    nationality = models.CharField(max_length=32, blank=True, default="Local")
    citizenship_status = models.CharField(max_length=32, blank=True, default="Citizen")
    residency_status = models.CharField(max_length=32, blank=True, default="LongTerm")

    # —— 地域/户籍 ——
    region = models.CharField(max_length=64, blank=True, default="LocalCity")
    hukou_type = models.CharField(max_length=16, blank=True, default="Urban")
    urban_rural = models.CharField(max_length=16, blank=True, default="Urban")
    is_local = models.BooleanField(default=True)             # 是否本地
    distance_to_office_km = models.FloatField(default=10.0)
    relocation_status = models.CharField(max_length=16, blank=True, default="None")

    # —— 教育背景（与训练保持一致） ——
    education_level = models.CharField(max_length=32, blank=True, default="Bachelor") # Bachelor/Master/PhD/…
    study_mode = models.CharField(max_length=16, blank=True, default="FullTime")      # FullTime/PartTime
    school_country = models.CharField(max_length=8, blank=True, default="NA")         # CN/NonCN/NA
    cn_tier = models.CharField(max_length=8, blank=True, default="Other")             # 985/211/Other/NA
    usnews_rank = models.IntegerField(default=0)                                      # 0 表示未知
    usnews_bucket = models.CharField(max_length=16, blank=True, default="NA")         # Top50/51-100/…/NA
    # 三个教育相关派生字段：有些模型会直接用；也可仅存 quality_score
    education_level_base = models.FloatField(default=0.0)
    school_rank_factor = models.FloatField(default=1.0)
    education_quality_score = models.FloatField(default=1.0)

    # —— 组织/入职信息 ——
    department = models.CharField(max_length=32, blank=True, default="Engineering")
    job_level = models.CharField(max_length=16, blank=True, default="IC")
    hire_date = models.DateField(null=True, blank=True)  # 可用于离线计算 tenure_years

    # —— 健康/特殊状态（基本不常改，放静态档案以便 HR 维护） ——
    disability_flag = models.BooleanField(default=False)
    disability_type = models.CharField(max_length=32, blank=True, default="none")
    has_chronic_disease = models.BooleanField(default=False)
    chronic_severity = models.CharField(max_length=16, blank=True, default="none")
    chronic_count = models.IntegerField(default=0)
    mental_health_status = models.CharField(max_length=16, blank=True, default="ok")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Employee Profile (Static)"
        verbose_name_plural = "Employee Profiles (Static)"
        indexes = [
            models.Index(fields=["user"]),
            models.Index(fields=["department", "job_level"]),
            models.Index(fields=["region"]),
        ]

    def __str__(self):
        return f"StaticProfile<{self.user}>"
