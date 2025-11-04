from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models_chat import ChatThread, ChatMessage, ChatMembership

User = get_user_model()

class UserLiteSer(serializers.ModelSerializer):
    avatar_url = serializers.SerializerMethodField()
    class Meta:
        model = User
        fields = ("id", "username", "first_name", "last_name", "avatar_url")

    def get_avatar_url(self, obj):
        avatar = getattr(obj, "avatar_url", None) or getattr(obj, "avatar", None)
        if hasattr(avatar, "url"):
            avatar = avatar.url
        req = self.context.get("request")
        try:
            return req.build_absolute_uri(avatar) if (req and avatar) else (avatar or "")
        except Exception:
            return avatar or ""

class ChatMessageSer(serializers.ModelSerializer):
    sender = UserLiteSer(read_only=True)
    class Meta:
        model = ChatMessage
        fields = ("id","thread","sender","content","attachments","created_at","edited_at","recalled_at","meta")

class ChatThreadSer(serializers.ModelSerializer):
    participants = UserLiteSer(many=True, read_only=True)
    unread = serializers.SerializerMethodField()
    class Meta:
        model = ChatThread
        fields = ("id","kind","title","slug","dept_id","participants","last_message_at","created_at","unread")

    def get_unread(self, obj: ChatThread):
        user = self.context.get("request").user
        try:
            mem = ChatMembership.objects.get(thread=obj, user=user)
            last_id = mem.last_read_id or 0
            return obj.messages.filter(id__gt=last_id).count()
        except ChatMembership.DoesNotExist:
            return 0

