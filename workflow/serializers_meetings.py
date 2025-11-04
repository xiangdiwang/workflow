from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models_collab import Meeting, Task  # 复用现有模型
from .models_meetings import MeetingActionItem

User = get_user_model()

def has_field(model, name: str) -> bool:
    return any(getattr(f, "name", None) == name for f in model._meta.get_fields())

def concrete_fields(model):
    return [f.name for f in model._meta.get_fields() if getattr(f, "concrete", False) and not getattr(f, "many_to_many", False)]

MEETING_FIELDS = concrete_fields(Meeting)
TASK_FIELDS    = concrete_fields(Task)

class UserLiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name"]

class MeetingActionItemSerializer(serializers.ModelSerializer):
    assignee = UserLiteSerializer(read_only=True)
    if_has_assignee = has_field(MeetingActionItem, "assignee")
    if if_has_assignee:
        assignee_id = serializers.PrimaryKeyRelatedField(
            queryset=User.objects.all(), source="assignee", write_only=True, required=False
        )

    class Meta:
        model = MeetingActionItem
        base = ["id","title","description","status","due_date","meeting","created_at","updated_at"]
        fields = base + (["assignee","assignee_id"] if has_field(MeetingActionItem,"assignee") else [])
        read_only_fields = ("meeting","created_at","updated_at")

class MeetingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meeting
        fields = MEETING_FIELDS  # 自动与现有 Meeting 对齐

class MeetingDetailSerializer(MeetingSerializer):
    action_items = MeetingActionItemSerializer(many=True, read_only=True)
    class Meta(MeetingSerializer.Meta):
        fields = MEETING_FIELDS + ["action_items"]

class TaskSerializer(serializers.ModelSerializer):
    # 如果 Task 有 assignee 字段，则提供展开 + *_id 写入
    if_has_assignee = has_field(Task, "assignee")
    if if_has_assignee:
        assignee = UserLiteSerializer(read_only=True)
        assignee_id = serializers.PrimaryKeyRelatedField(
            queryset=User.objects.all(), source="assignee", write_only=True, required=False
        )

    class Meta:
        model = Task
        preferred = ["id","team_id","title","description","status","due_date","meeting","created_at","updated_at"]
        fields = [f for f in preferred if f in TASK_FIELDS] + (["assignee","assignee_id"] if has_field(Task,"assignee") else [])
        read_only_fields = tuple(f for f in ["created_at","updated_at"] if f in TASK_FIELDS)
