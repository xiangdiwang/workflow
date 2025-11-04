from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import DailyPlan, DailyReport

User = get_user_model()

class UserLiteSerializer(serializers.ModelSerializer):
    """轻量版用户信息（避免重复复杂序列化）"""
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name"]

class DailyPlanSerializer(serializers.ModelSerializer):
    user = UserLiteSerializer(read_only=True)

    class Meta:
        model = DailyPlan
        fields = ["id", "user", "date", "content", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "user", "created_at", "updated_at"]

class DailyReportSerializer(serializers.ModelSerializer):
    user = UserLiteSerializer(read_only=True)

    class Meta:
        model = DailyReport
        fields = ["id", "user", "date", "content", "is_qualified", "score", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "user", "created_at", "updated_at"]
