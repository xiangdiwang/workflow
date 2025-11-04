# workflow/admin_profiles.py
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from .models_profile import EmployeeStaticProfile

# ---------- helpers ----------
User = get_user_model()

def _has_field(model, name: str) -> bool:
    try:
        return any(f.name == name for f in model._meta.fields)
    except Exception:
        return False

def _pick_first(model, candidates):
    for n in candidates:
        if _has_field(model, n):
            return n
    return None

USER_HAS_AVATAR = _has_field(User, "avatar")
PROFILE_HAS_AVATAR = _has_field(EmployeeStaticProfile, "avatar")

# ---------- EmployeeStaticProfile Admin ----------
@admin.register(EmployeeStaticProfile)
class EmployeeStaticProfileAdmin(admin.ModelAdmin):
    # 这些字段均在你项目中存在（以你贴的字段清单为准）
    list_display = (
        "user", "gender", "marital_status", "is_local",
        "education_level", "study_mode", "school_country", "cn_tier",
        "usnews_bucket", "education_quality_score",
        "department", "job_level", "hire_date", "updated_at",
    )
    list_filter = (
        "gender", "marital_status", "is_local",
        "education_level", "study_mode", "school_country", "cn_tier",
        "usnews_bucket", "department", "job_level",
    )
    search_fields = ("user__username", "user__first_name", "user__last_name", "user__email")
    ordering = ("-updated_at",)

    # 若 Profile 上存在 avatar 字段，提供预览并纳入编辑页
    if PROFILE_HAS_AVATAR:
        readonly_fields = ("created_at", "updated_at", "avatar_preview")
        def avatar_preview(self, obj):
            file = getattr(obj, "avatar", None)
            if not file:
                return "-"
            url = file.url if hasattr(file, "url") else str(file)
            return format_html(
                '<img src="{}" style="height:48px;width:48px;border-radius:50%;object-fit:cover;" />',
                url
            )
        avatar_preview.short_description = "Avatar"
    else:
        readonly_fields = ("created_at", "updated_at")

    base_basic_fields = (
        "gender", "marital_status", "is_local",
        "education_level", "study_mode", "school_country",
        "cn_tier", "usnews_bucket", "education_quality_score",
    )
    basic_fields = tuple(f for f in base_basic_fields if _has_field(EmployeeStaticProfile, f))
    if PROFILE_HAS_AVATAR:
        basic_fields = basic_fields + ("avatar",)

    fieldsets = (
        (_("User / Organization"), {
            "fields": tuple(f for f in ("user","department","job_level","hire_date")
                            if _has_field(EmployeeStaticProfile, f) or f == "user")
        }),
        (_("Basic Information"), {
            "fields": basic_fields + (("avatar_preview",) if PROFILE_HAS_AVATAR else tuple())
        }),
        (_("Meta"), {
            "classes": ("collapse",),
            "fields": tuple(f for f in ("created_at","updated_at") if _has_field(EmployeeStaticProfile, f))
        }),
    )

# 作为 User 的内联
class EmployeeStaticProfileInline(admin.StackedInline):
    model = EmployeeStaticProfile
    can_delete = False
    fk_name = "user"
    extra = 0
    base_fields = (
        "department","job_level","hire_date",
        "gender","marital_status","is_local",
        "education_level","study_mode","school_country",
        "cn_tier","usnews_bucket","education_quality_score",
    )
    fields = tuple(f for f in base_fields if _has_field(EmployeeStaticProfile, f))
    if PROFILE_HAS_AVATAR:
        fields = fields + ("avatar",)

# 重新注册 User，把内联挂上；若 User 自身有 avatar 也会显示
try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass

@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    inlines = [EmployeeStaticProfileInline]

    def get_fieldsets(self, request, obj=None):
        fs = list(super().get_fieldsets(request, obj))
        if USER_HAS_AVATAR:
            fs.append((_("Profile"), {"fields": ("avatar",)}))
        return fs

    def get_add_fieldsets(self, request):
        fs = list(super().get_add_fieldsets(request))
        if USER_HAS_AVATAR:
            fs.append((_("Profile"), {"fields": ("avatar",)}))
        return fs

# ----------（可选）动态快照 Admin：按实际字段自动适配，避免系统检查错误 ----------
try:
    from .models_timeseries import EmployeeDynamicSnapshot as Snap

    DATE_FIELD = _pick_first(Snap, ["date","day","snapshot_date","ts","created_at"])
    USER_FIELD = "user" if _has_field(Snap, "user") else None
    NUM_FIELDS = [f for f in [
        "todo","doing","blocked","done",
        "open","in_progress","completed","backlog",
        "total","points","burned","remaining"
    ] if _has_field(Snap, f)]

    LIST_DISPLAY = tuple([x for x in ("id", USER_FIELD, DATE_FIELD) if x]) + tuple(NUM_FIELDS)

    @admin.register(Snap)
    class EmployeeDynamicSnapshotAdmin(admin.ModelAdmin):
        list_display = LIST_DISPLAY or ("id",)
        if DATE_FIELD:
            list_filter = (DATE_FIELD,)
            ordering = (f"-{DATE_FIELD}",)
        else:
            ordering = ("-id",)
except Exception:
    # 没有该模型或字段不匹配时，静默跳过注册，防止 SystemCheckError
    pass



