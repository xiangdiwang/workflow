from django.db import models
from django.contrib.auth import get_user_model
from django.utils.text import slugify

User = get_user_model()

def dm_slug_for(u1: User, u2: User) -> str:
    a = (u1.username or "").lower()
    b = (u2.username or "").lower()
    x, y = (a, b) if a <= b else (b, a)
    return f"dm-{x}-{y}"

class ChatThread(models.Model):
    KIND_CHOICES = (
        ("public", "Public"),
        ("dept",   "Department"),
        ("group",  "Group"),
        ("dm",     "Direct"),
        ("xdm",    "CrossDirect"),
    )
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="dm")
    title = models.CharField(max_length=120, blank=True, default="")
    slug = models.SlugField(max_length=160, unique=True)  # 不要 blank/null

    # 归属（最小化实现：仅记录部门 id；公司有需要再扩展）
    dept_id = models.IntegerField(null=True, blank=True)

    participants = models.ManyToManyField(User, related_name="chat_threads", blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="created_threads")
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["last_message_at"]),
            models.Index(fields=["kind", "dept_id"]),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = self.title or f"{self.kind}-{self.pk or ''}"
            self.slug = slugify(base)[:150]
        super().save(*args, **kwargs)

class ChatMembership(models.Model):
    """成员关系 + 未读进度"""
    ROLE_CHOICES = (("owner","owner"), ("admin","admin"), ("member","member"))
    thread = models.ForeignKey(ChatThread, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="chat_memberships")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="member")
    joined_at = models.DateTimeField(auto_now_add=True)
    last_read_id = models.IntegerField(null=True, blank=True)
    is_muted = models.BooleanField(default=False)

    class Meta:
        unique_together = ("thread", "user")
        indexes = [models.Index(fields=["user","thread"])]

class ChatMessage(models.Model):
    thread = models.ForeignKey(ChatThread, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="sent_messages")
    content = models.TextField(blank=True, default="")
    attachments = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    recalled_at = models.DateTimeField(null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["thread", "-created_at"]),
            models.Index(fields=["sender", "-created_at"]),
        ]

class ChatAudit(models.Model):
    ACTIONS = (("send", "send"), ("edit", "edit"), ("recall", "recall"))
    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name="audits")
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=10, choices=ACTIONS)
    at = models.DateTimeField(auto_now_add=True)
    meta = models.JSONField(default=dict, blank=True)

