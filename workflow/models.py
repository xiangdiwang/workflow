# filename: workflow/models.py
from django.db import models
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.conf import settings
from django.utils import timezone
from river.models.fields.state import StateField
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models_org import Department, DepartmentMember  # noqa: F401

# === 统一导入 Daily & Brand 模型 ===
from .models_daily import DailyPlan, DailyReport, DailyConfig, DailyStatus
from .models_settings import BrandConfig  # ✅ 新增：确保 BrandConfig 被注册

User = get_user_model()


# =========================
# Requests
# =========================
class RequestCategory(models.TextChoices):
    GENERAL  = 'general',  'General'
    PURCHASE = 'purchase', 'Purchase'
    TRAVEL   = 'travel',   'Travel'
    LEAVE    = 'leave',    'Leave'
    INCIDENT = 'incident', 'Incident'


class Request(models.Model):
    title     = models.CharField(max_length=200)
    applicant = models.ForeignKey(User, on_delete=models.PROTECT, related_name="requests")
    status    = StateField(editable=False)  # django-river 的状态字段
    due_at    = models.DateTimeField(null=True, blank=True)
    category  = models.CharField(
        max_length=20, choices=RequestCategory.choices,
        default=RequestCategory.GENERAL, db_index=True
    )
    payload   = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # 指派必须处理人
    must_handler = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="must_handle_requests"
    )

    # 请求关闭时间
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("can_assign_must_handler", "Can assign must handler"),
            ("can_approve", "Can approve/transition request"),
            ("can_view_all", "Can view all requests"),
        ]

    def __str__(self) -> str:
        return f"[{self.pk}] {self.title}"

    @property
    def is_overdue(self) -> bool:
        """请求未关闭且已过截止时间则判定为逾期"""
        return bool(self.due_at and not self.closed_at and timezone.now() > self.due_at)


class RequestComment(models.Model):
    request    = models.ForeignKey("Request", on_delete=models.CASCADE, related_name="comments")
    author     = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    content    = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class RequestAttachment(models.Model):
    request    = models.ForeignKey("Request", on_delete=models.CASCADE, related_name="attachments")
    uploader   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    file       = models.FileField(upload_to="attachments/%Y/%m/")
    name       = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RequestAuditLog(models.Model):
    request    = models.ForeignKey("Request", on_delete=models.CASCADE, related_name="audit_logs")
    actor      = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    src        = models.CharField(max_length=64)   # from_state label
    dest       = models.CharField(max_length=64)   # to_state label
    comment    = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


# =========================
# User Profile
# =========================
class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    avatar = models.ImageField(upload_to="avatars/%Y/%m/", null=True, blank=True)

    def __str__(self):
        return f"Profile({self.user_id})"

    @property
    def avatar_url(self) -> str:
        try:
            return self.avatar.url if self.avatar else ""
        except Exception:
            return ""


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)


# =========================
# Announcements & Notifications
# =========================
class Tag(models.Model):
    name = models.CharField(max_length=64, unique=True)

    def __str__(self):
        return self.name


class Announcement(models.Model):
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)  # 可用 Markdown
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="announcements_created")

    aud_groups = models.ManyToManyField(Group, blank=True, related_name="announcements")
    aud_users  = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="announcements")
    aud_tags   = models.ManyToManyField(Tag, blank=True, related_name="announcements")

    require_receipt = models.BooleanField(default=False)  # 是否需要“确认知悉”
    require_reply   = models.BooleanField(default=False)  # 是否需要文字回复
    pinned = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-pinned", "-created_at")

    def __str__(self):
        return f"Announcement({self.id}) {self.title}"


class AnnouncementReceipt(models.Model):
    announcement     = models.ForeignKey(Announcement, on_delete=models.CASCADE, related_name="receipts")
    user             = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="announcement_receipts")
    read_at          = models.DateTimeField(null=True, blank=True)
    acknowledged_at  = models.DateTimeField(null=True, blank=True)  # 点击“我已知悉”
    reply_text       = models.TextField(blank=True)
    replied_at       = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = (("announcement", "user"),)


class Notification(models.Model):
    user    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    verb    = models.CharField(max_length=64)   # 'announcement', 'poll', 'workflow_done'…
    title   = models.CharField(max_length=200)
    payload = models.JSONField(default=dict, blank=True)  # e.g. {"type":"announcement","id":1}
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"Notification({self.id}) to {self.user_id}: {self.verb}"


# =========================
# Surveys
# =========================
class Survey(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_anonymous = models.BooleanField(default=False)
    allow_multiple_submissions = models.BooleanField(default=False)
    start_at = models.DateTimeField(null=True, blank=True)
    end_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="surveys_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # 受众（沿用公告：用户 / 组 / 标签）
    aud_users  = models.ManyToManyField(User, blank=True, related_name="surveys_audience_users")
    aud_groups = models.ManyToManyField(Group, blank=True, related_name="surveys_audience_groups")
    aud_tags   = models.ManyToManyField("workflow.Tag", blank=True, related_name="surveys_audience_tags")

    pinned = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"[Survey] {self.title}"

    @property
    def is_active(self):
        now = timezone.now()
        if self.start_at and now < self.start_at:
            return False
        if self.end_at and now > self.end_at:
            return False
        return True


class SurveyQuestion(models.Model):
    SINGLE = "single"
    MULTI = "multi"
    TEXT = "text"
    NUMBER = "number"
    RATING = "rating"

    TYPE_CHOICES = [
        (SINGLE, "Single choice"),
        (MULTI,  "Multiple choice"),
        (TEXT,   "Text"),
        (NUMBER, "Number"),
        (RATING, "Rating"),
    ]

    survey   = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name="questions")
    text     = models.CharField(max_length=500)
    type     = models.CharField(max_length=10, choices=TYPE_CHOICES)
    required = models.BooleanField(default=True)
    order    = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Q{self.order} {self.text[:30]}"


class SurveyOption(models.Model):
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE, related_name="options")
    text     = models.CharField(max_length=200)
    order    = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Opt{self.order} {self.text[:24]}"


class SurveyResponse(models.Model):
    survey      = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name="responses")
    user        = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="survey_responses")
    submitted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        u = self.user.username if self.user else "anonymous"
        return f"Resp<{self.id}> {u} -> {self.survey_id}"


class SurveyAnswer(models.Model):
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE, related_name="answers")
    # 对于 single/multi，用 option；对于 text/number/rating，用 value_*
    option       = models.ForeignKey(SurveyOption, null=True, blank=True, on_delete=models.SET_NULL, related_name="answers")
    value_text   = models.TextField(blank=True)
    value_number = models.FloatField(null=True, blank=True)
    value_rating = models.IntegerField(null=True, blank=True)

    def __str__(self):
        return f"Ans<{self.id}> Q{self.question_id}"

from .models_chat import ChatThread, ChatMessage, ChatAudit

class ChatRoomMessage(models.Model):
    room = models.CharField(max_length=128, db_index=True)  # lobby / dept-1 / dm-alice-bob
    username = models.CharField(max_length=150)             # 冗余展示名
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="room_messages")
    text = models.TextField()
    ts = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ts"]
        indexes = [models.Index(fields=["room", "-ts"])]

    def __str__(self):
        return f"[{self.room}] {self.username}: {self.text[:20]}"