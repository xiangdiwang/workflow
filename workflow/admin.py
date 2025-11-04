# filename: workflow/admin.py
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django import forms
from django.forms import widgets as form_widgets
from .models_scoring import ScoringAudit, ScoreRun, ScoringLog

from .models import (
    UserProfile,
    Request,
    RequestAttachment,
    RequestComment,
    RequestAuditLog,
    # --- Announcements ---
    Announcement,
    AnnouncementReceipt,
    Notification,
    Tag,
    # --- Surveys ---
    Survey,
    SurveyQuestion,
    SurveyOption,
    SurveyResponse,
    SurveyAnswer,
)
# ★ Home（可配置首页）
from .models_home import Topic, NewsSource, NewsItem, Goal, HomeWidget

User = get_user_model()


# -------- User & Profile --------
class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    fk_name = "user"
    extra = 0
    fields = ("avatar",)
    verbose_name = "Profile"
    verbose_name_plural = "Profile"

# 避免重复注册
try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass

@admin.register(ScoreRun)
class ScoreRunAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "progress", "team_id", "total", "processed", "success", "failed", "created_by", "created_at")
    list_filter  = ("status", "team_id")
    search_fields = ("id", "note")
    readonly_fields = ("created_at", "updated_at", "started_at", "finished_at", "progress")

@admin.register(ScoringLog)
class ScoringLogAdmin(admin.ModelAdmin):
    list_display = ("id", "run", "user", "score", "window", "created_at")
    list_filter  = ("run",)
    search_fields = ("user__username", "user__id", "run__id")

@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    inlines = [UserProfileInline]
    list_display = ("username", "email", "first_name", "last_name", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name")


# -------- Request module --------
@admin.register(Request)
class RequestAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "status", "applicant", "due_at", "created_at", "closed_at")
    search_fields = ("title", "applicant__username")
    list_filter = ("status", "category", "created_at", "due_at", "closed_at")
    date_hierarchy = "created_at"
    autocomplete_fields = ("applicant",)
    ordering = ("-created_at",)

@admin.register(RequestAttachment)
class RequestAttachmentAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "uploader", "created_at")
    search_fields = ("name", "uploader__username")
    autocomplete_fields = ("uploader",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

@admin.register(RequestComment)
class RequestCommentAdmin(admin.ModelAdmin):
    list_display = ("id", "author", "created_at")
    search_fields = ("author__username", "content")
    autocomplete_fields = ("author",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

@admin.register(RequestAuditLog)
class RequestAuditLogAdmin(admin.ModelAdmin):
    list_display = ("id", "actor", "src", "dest", "created_at")
    search_fields = ("actor__username", "comment")
    list_filter = ("src", "dest", "created_at")
    autocomplete_fields = ("actor",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)


# -------- Announcements / Notifications --------
@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "created_by", "pinned", "expires_at", "created_at")
    search_fields = ("title", "body", "created_by__username")
    list_filter = ("pinned", "expires_at", "created_at")
    filter_horizontal = ("aud_groups", "aud_users", "aud_tags")
    autocomplete_fields = ("created_by",)
    date_hierarchy = "created_at"
    ordering = ("-pinned", "-created_at")

@admin.register(AnnouncementReceipt)
class AnnouncementReceiptAdmin(admin.ModelAdmin):
    list_display = ("id", "announcement", "user", "read_at", "acknowledged_at", "replied_at")
    search_fields = ("announcement__title", "user__username", "reply_text")
    list_filter = ("read_at", "acknowledged_at", "replied_at")
    autocomplete_fields = ("announcement", "user")
    date_hierarchy = "read_at"
    ordering = ("-read_at", "-acknowledged_at", "-replied_at")

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "verb", "title", "created_at", "read_at")
    search_fields = ("title", "verb", "user__username")
    list_filter = ("verb", "created_at", "read_at")
    autocomplete_fields = ("user",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)
    ordering = ("name",)


# -------- Survey --------
class SurveyOptionInline(admin.TabularInline):
    model = SurveyOption
    extra = 0

class SurveyQuestionInline(admin.StackedInline):
    model = SurveyQuestion
    extra = 0
    # Django 不支持嵌套 Inline；选项在独立 Admin 里维护
    # inlines = [SurveyOptionInline]

@admin.register(Survey)
class SurveyAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "is_anonymous", "allow_multiple_submissions",
                    "start_at", "end_at", "created_by", "created_at")
    search_fields = ("title",)
    filter_horizontal = ("aud_users", "aud_groups", "aud_tags")
    autocomplete_fields = ("created_by",)
    date_hierarchy = "start_at"
    ordering = ("-created_at",)
    inlines = (SurveyQuestionInline,)

@admin.register(SurveyQuestion)
class SurveyQuestionAdmin(admin.ModelAdmin):
    list_display = ("id", "survey", "order", "type", "text", "required")
    search_fields = ("text",)
    list_filter = ("type", "required")
    autocomplete_fields = ("survey",)
    ordering = ("survey", "order")

@admin.register(SurveyOption)
class SurveyOptionAdmin(admin.ModelAdmin):
    list_display = ("id", "question", "order", "text")
    search_fields = ("text",)
    autocomplete_fields = ("question",)
    ordering = ("question", "order")

@admin.register(SurveyResponse)
class SurveyResponseAdmin(admin.ModelAdmin):
    list_display = ("id", "survey", "user", "submitted_at")
    search_fields = ("survey__title", "user__username")
    autocomplete_fields = ("survey", "user")
    date_hierarchy = "submitted_at"
    ordering = ("-submitted_at",)

@admin.register(SurveyAnswer)
class SurveyAnswerAdmin(admin.ModelAdmin):
    list_display = ("id", "response", "question", "option", "value_text", "value_number", "value_rating")
    search_fields = ("question__text", "value_text")
    autocomplete_fields = ("response", "question", "option")
    ordering = ("response", "question")


# -------- Home (configurable Home) --------
class _JSONTextAdminMixin:
    """在不引入第三方包的前提下，让 JSON/数组字段用 Textarea 展示。"""
    formfield_overrides = {
        # PostgreSQL JSONField / Django JSONField 都会落到此类
        # 注意：不改变语义，仅 UI 呈现为多行编辑框
        # pylint: disable=E1101
        # type: ignore[attr-defined]
        # noqa: E261
    }

    def formfield_for_dbfield(self, db_field, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, **kwargs)
        if db_field.get_internal_type() in ("JSONField",):
            formfield.widget = form_widgets.AdminTextareaWidget(attrs={"rows": 6, "style": "font-family: monospace"})
        # 一些 ArrayField(roles) 在 Admin 中也用 Textarea 更直观（若是 CharField(multi) 可忽略）
        if db_field.name in ("visible_roles", "tags"):
            formfield.widget = form_widgets.AdminTextareaWidget(attrs={"rows": 3})
        return formfield

@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "sort")
    ordering = ("sort", "id")
    search_fields = ("name",)

@admin.register(NewsSource)
class NewsSourceAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "kind", "enabled", "url", "topic")
    list_filter = ("kind", "enabled", "topic")
    search_fields = ("name", "url")
    autocomplete_fields = ("topic",)
    ordering = ("name",)

@admin.action(description="置顶所选新闻")
def make_pinned(modeladmin, request, queryset):
    queryset.update(pinned=True)

@admin.action(description="取消置顶")
def make_unpinned(modeladmin, request, queryset):
    queryset.update(pinned=False)

@admin.register(NewsItem)
class NewsItemAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "source", "topic", "pinned", "published_at", "created_at")
    list_filter = ("pinned", "topic", "source", "published_at", "created_at")
    search_fields = ("title", "summary", "url")
    date_hierarchy = "published_at"
    autocomplete_fields = ("source", "topic")
    ordering = ("-pinned", "-published_at", "-created_at")
    actions = (make_pinned, make_unpinned,)

@admin.register(Goal)
class GoalAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "owner_name", "progress", "due", "pinned")
    list_filter = ("pinned", "due")
    search_fields = ("title", "owner_name")
    ordering = ("-pinned", "due", "id")

@admin.action(description="启用所选 Widget")
def enable_widgets(modeladmin, request, queryset):
    queryset.update(enabled=True)

@admin.action(description="禁用所选 Widget")
def disable_widgets(modeladmin, request, queryset):
    queryset.update(enabled=False)

@admin.register(HomeWidget)
class HomeWidgetAdmin(_JSONTextAdminMixin, admin.ModelAdmin):
    list_display = (
        "id", "kind", "area", "sort", "enabled", "title", "icon",
        "col_span", "row_span", "data_source", "updated_at",
    )
    list_filter = ("kind", "area", "enabled", "data_source", "updated_at")
    search_fields = ("id", "kind", "title", "subtitle", "icon")
    list_editable = ("sort", "enabled", "icon", "col_span", "row_span", "data_source")
    readonly_fields = ("created_at", "updated_at")
    ordering = ("area", "sort", "id")
    actions = (enable_widgets, disable_widgets)

    fieldsets = (
        ("Basic", {"fields": ("enabled", "kind", "area", "sort", "title", "subtitle", "icon")}),
        ("Layout", {"fields": ("col_span", "row_span")}),
        ("Data Source", {"fields": ("data_source", "query_params")}),
        ("Visibility", {"fields": ("visible_roles",)}),
        ("Config", {"fields": ("config_json",)}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

from .models import DailyPlan, DailyReport

# --- WS 房间历史（简版） ---
from .models import ChatRoomMessage  # 来自 models.py

@admin.register(ChatRoomMessage)
class ChatRoomMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "room", "username", "ts", "short_text")
    search_fields = ("room", "username", "text")
    list_filter = ("room",)
    date_hierarchy = "ts"
    ordering = ("-ts",)

    def short_text(self, obj):
        t = (obj.text or "").strip()
        return (t[:60] + "…") if len(t) > 60 else t
    short_text.short_description = "text"


# --- 你已有的线程制聊天（三表） ---
from .models_chat import ChatThread, ChatMessage, ChatAudit  # 来自 models_chat.py

@admin.register(ChatThread)
class ChatThreadAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "created_by", "last_message_at", "created_at")
    search_fields = ("id", "created_by__username")
    list_filter = ("kind", "created_at")
    autocomplete_fields = ("created_by", "participants")
    filter_horizontal = ("participants",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "thread", "sender_username", "created_at", "short_content")
    search_fields = ("content", "sender__username", "thread__id")
    list_filter = ("created_at",)
    autocomplete_fields = ("thread", "sender")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def sender_username(self, obj):
        return getattr(obj.sender, "username", "-")
    sender_username.short_description = "sender"

    def short_content(self, obj):
        t = (obj.content or "").strip()
        return (t[:60] + "…") if len(t) > 60 else t
    short_content.short_description = "content"

@admin.register(ChatAudit)
class ChatAuditAdmin(admin.ModelAdmin):
    # 注意：时间字段是 at，不是 created_at
    list_display = ("id", "message", "actor", "action", "at")
    search_fields = ("action", "actor__username")
    list_filter = ("action", "at")
    autocomplete_fields = ("message", "actor")
    date_hierarchy = "at"
    ordering = ("-at",)

from .models_scoring import ScoringAudit

@admin.register(ScoringAudit)
class ScoringAuditAdmin(admin.ModelAdmin):
    list_display = ("id","employee","requester","score","risk_band","model_version","created_at")
    list_filter = ("risk_band","model_version","used_sensitive","created_at")
    search_fields = ("employee__username","requester__username")
    ordering = ("-created_at",)

from . import admin_scoring

# workflow/admin.py（追加到文件末尾或合适位置）
from .models_features import EmployeeFeaturesLatest, DeptMetricsDaily

@admin.register(EmployeeFeaturesLatest)
class EmployeeFeaturesLatestAdmin(admin.ModelAdmin):
    list_display = (
        "user_id","department","job_level","region","end_at",
        "kpi_score","workload_hours","response_min","daily_count_30d",
        "trainings_90d","training_hours_90d","late_days_90d","sick_days_90d",
        "tenure_years","education_quality_score","updated_at",
    )
    list_filter = ("department","job_level","region","updated_at")
    search_fields = ("user__username","department","region")
    ordering = ("-updated_at",)
    autocomplete_fields = ("user",)

@admin.register(DeptMetricsDaily)
class DeptMetricsDailyAdmin(admin.ModelAdmin):
    list_display = ("dept","dt","n","kpi_mean","workload_mean","created_at")
    list_filter = ("dept","dt")
    search_fields = ("dept",)
    date_hierarchy = "dt"
    ordering = ("-dt","dept")

    def n(self, obj): return (obj.stats or {}).get("n")
    def kpi_mean(self, obj): return (obj.stats or {}).get("kpi_mean")
    def workload_mean(self, obj): return (obj.stats or {}).get("workload_mean")


# -------- Teams / Projects / Tasks / Meetings（collab） --------
from .models_collab import Team, TeamMember, Project, Task, ProgressUpdate, Meeting

class TeamMemberInline(admin.TabularInline):
    model = TeamMember
    extra = 1
    autocomplete_fields = ("user",)

@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "source", "created_at")
    search_fields = ("name", "owner__username")
    autocomplete_fields = ("owner",)
    inlines = [TeamMemberInline]

class ProgressInline(admin.TabularInline):
    model = ProgressUpdate
    extra = 0
    autocomplete_fields = ("author",)

@admin.register(ProgressUpdate)
class ProgressUpdateAdmin(admin.ModelAdmin):
    list_display = ("id", "task", "author", "percent", "created_at")
    search_fields = ("task__title", "author__username")
    autocomplete_fields = ("task", "author")
    date_hierarchy = "created_at"

@admin.register(Meeting)
class MeetingAdmin(admin.ModelAdmin):
    list_display = ("id", "team", "title", "room_slug", "start_at", "end_at", "created_at")
    search_fields = ("title", "team__name", "room_slug")
    autocomplete_fields = ("team",)

# 可能还有其它 Admin（如 profiles）
from .admin_profiles import *  # 保留你既有的注册


# ---------- Safe helpers（用于 Project/Task 安全注册） ----------
def has_field(model, name: str) -> bool:
    """检查模型是否存在名为 name 的字段（排除反向关系）。"""
    for f in model._meta.get_fields():
        if getattr(f, "concrete", False) and not getattr(f, "many_to_many", False):
            if getattr(f, "name", None) == name:
                return True
    return False

def rel_names(model, kind: str):
    """返回模型上的关系字段名。kind='fk' 或 'm2m'。"""
    names = []
    for f in model._meta.get_fields():
        if getattr(f, "is_relation", False):
            if kind == "fk" and getattr(f, "many_to_one", False):
                names.append(f.name)
            if kind == "m2m" and getattr(f, "many_to_many", False):
                names.append(f.name)
    return names

def text_field_names(model):
    """返回文本类字段名，用于 Admin.search_fields。"""
    names = []
    for f in model._meta.get_fields():
        if getattr(f, "concrete", False) and not getattr(f, "many_to_many", False):
            try:
                itype = f.get_internal_type()
            except Exception:
                itype = ""
            if itype in ("CharField", "TextField", "SlugField", "EmailField"):
                names.append(f.name)
    return names


# ---------- SAFE Project Admin ----------
# 先卸载，避免 AlreadyRegistered
try:
    admin.site.unregister(Project)
except admin.sites.NotRegistered:
    pass

# 自适应 list_display（根据真实存在的字段添加）
PROJECT_LIST = []
for cand in ["id", "name", "title", "status", "team", "team_id", "start_at", "starts_at"]:
    if has_field(Project, cand):
        PROJECT_LIST.append(cand)
# 兜底显示 end 时间（模型里可能叫 end_at / ends_at / end_date）
PROJECT_LIST.append("end_at_display")

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = PROJECT_LIST

    def end_at_display(self, obj):
        for n in ("end_at", "ends_at", "end_date"):
            if hasattr(obj, n):
                return getattr(obj, n)
        return None
    end_at_display.short_description = "End"


# ---------- SAFE Task Admin ----------
# 先卸载，避免 AlreadyRegistered
try:
    admin.site.unregister(Task)
except admin.sites.NotRegistered:
    pass

# 动态 list_display
TASK_LIST = []
for cand in ["id", "team", "team_id", "title", "status", "assignee", "created_by", "due_date"]:
    if has_field(Task, cand):
        TASK_LIST.append(cand)

# 关系字段存在才启用 autocomplete / filter_horizontal
FKS  = set(rel_names(Task, "fk"))
M2MS = set(rel_names(Task, "m2m"))
TASK_AUTOCOMPLETE = [n for n in ["team", "created_by", "assignee"] if n in FKS]
TASK_HORIZONTAL   = [n for n in ["assignees"] if n in M2MS]

@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = TASK_LIST
    autocomplete_fields = TASK_AUTOCOMPLETE
    filter_horizontal = TASK_HORIZONTAL
    # ProgressUpdateAdmin.autocomplete_fields 要求 TaskAdmin 提供 search_fields
    _sf = text_field_names(Task)
    if not _sf:
        _sf = ["id__exact"]  # 没有文本列则回退到按主键精确匹配
    search_fields = _sf
