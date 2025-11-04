# -*- coding: utf-8 -*-
from django.db import models
from django.conf import settings


class AiChatSession(models.Model):
    SCOPE_CHOICES = (("self", "Self"), ("team", "Team"), ("project", "Project"))
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_sessions")
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES, default="self")
    title = models.CharField(max_length=200, blank=True, default="")
    provider = models.CharField(max_length=50, default="aliyun")
    model = models.CharField(max_length=100, default="qwen-plus")
    system_prompt = models.TextField(blank=True, default="")
    meta = models.JSONField(blank=True, default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(auto_now=True)  # 用作排序/触发更新

    class Meta:
        ordering = ["-last_message_at", "-id"]

    def __str__(self):
        return f"Session({self.id}, {self.title})"


class AiMessage(models.Model):
    ROLE_CHOICES = (("system", "system"), ("user", "user"), ("assistant", "assistant"), ("tool", "tool"))
    session = models.ForeignKey(AiChatSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    content = models.TextField(blank=True, default="")
    cites = models.JSONField(blank=True, default=list)  # [{kind, ref_id, title, snippet, url}]
    token_in = models.IntegerField(null=True, blank=True)
    token_out = models.IntegerField(null=True, blank=True)
    latency_ms = models.IntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"Msg({self.id}, {self.role})"


class AIFile(models.Model):
    """通用文件存储（文档/图片等）"""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    file = models.FileField(upload_to="ai_docs/%Y/%m/%d/")
    name = models.CharField(max_length=255)
    mime = models.CharField(max_length=100, blank=True)
    size = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"AIFile({self.id}, {self.name})"

    @property
    def url(self):
        try:
            return self.file.url
        except Exception:
            return ""


class AiMessageAttachment(models.Model):
    """消息-文件 绑定关系"""
    message = models.ForeignKey(AiMessage, on_delete=models.CASCADE, related_name="file_links")
    file = models.ForeignKey(AIFile, on_delete=models.CASCADE, related_name="message_links")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("message", "file")
        ordering = ["id"]

