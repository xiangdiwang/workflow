# -*- coding: utf-8 -*-
from rest_framework import serializers
from .models_ai import AiChatSession, AiMessage, AIFile, AiMessageAttachment


def _repair_mojibake(s: str) -> str:
    if not isinstance(s, str) or not s:
        return s
    suspicious = ("Ã", "Â", "æ", "è", "ç", "�")
    if not any(ch in s for ch in suspicious):
        return s
    try:
        b = s.encode("latin1", errors="strict")
        fixed = b.decode("utf-8", errors="strict")
        # 只在出现中文时认为修复成功
        if any("\u4e00" <= ch <= "\u9fff" for ch in fixed):
            return fixed
    except Exception:
        pass
    return s


class AIFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIFile
        fields = ["id", "name", "mime", "size", "url", "created_at"]


class AiMessageSer(serializers.ModelSerializer):
    attachments = serializers.SerializerMethodField()

    class Meta:
        model = AiMessage
        fields = (
            "id",
            "role",
            "content",
            "cites",
            "attachments",
            "token_in",
            "token_out",
            "latency_ms",
            "error",
            "created_at",
        )

    def get_attachments(self, obj: AiMessage):
        links = AiMessageAttachment.objects.filter(message=obj).select_related("file")
        return AIFileSerializer([lnk.file for lnk in links], many=True).data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if isinstance(data.get("content"), str):
            data["content"] = _repair_mojibake(data["content"])
        return data


class AiChatSessionSer(serializers.ModelSerializer):
    messages = AiMessageSer(many=True, read_only=True)

    class Meta:
        model = AiChatSession
        fields = (
            "id",
            "title",
            "scope",
            "provider",
            "model",
            "system_prompt",
            "meta",
            "created_at",
            "last_message_at",
            "messages",
        )



