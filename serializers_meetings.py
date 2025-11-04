# workflow/serializers_meetings.py
from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models_meetings import Meeting, MeetingActionItem, Task

User = get_user_model()

class UserLiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name"]


class MeetingActionItemSerializer(serializers.ModelSerializer):
    assignee = UserLiteSerializer(read_only=True)
    assignee_id = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source="assignee", write_only=True, required=False
    )

    class Meta:
        model = MeetingActionItem
        fields = [
            "id", "title", "description", "status", "due_date",
            "assignee", "assignee_id", "meeting", "created_at", "updated_at"
        ]
        read_only_fields = ("meeting", "created_at", "updated_at")


class MeetingSerializer(serializers.ModelSerializer):
    participants = UserLiteSerializer(read_only=True, many=True)
    participant_ids = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), many=True, write_only=True, required=False, source="participants"
    )

    class Meta:
        model = Meeting
        fields = [
            "id", "title", "team_id", "project_id", "room_slug",
            "starts_at", "ends_at", "notes", "participants", "participant_ids",
            "created_at", "updated_at"
        ]


class MeetingDetailSerializer(MeetingSerializer):
    action_items = MeetingActionItemSerializer(many=True, read_only=True)

    class Meta(MeetingSerializer.Meta):
        fields = MeetingSerializer.Meta.fields + ["action_items"]


class TaskSerializer(serializers.ModelSerializer):
    assignee = UserLiteSerializer(read_only=True)
    assignee_id = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source="assignee", write_only=True, required=False
    )

    class Meta:
        model = Task
        fields = [
            "id", "team_id", "title", "description", "status", "due_date",
            "assignee", "assignee_id", "meeting", "created_at", "updated_at"
        ]
        read_only_fields = ("created_at", "updated_at")