from django.contrib.auth import get_user_model
from rest_framework import serializers
from .models_collab import Team, TeamMember, Project, Task, ProgressUpdate, Meeting

try:
    from workflow.models_collab import ProjectMetricSnapshot as Snapshot
except Exception:
    from workflow.models import ProjectMetricSnapshot as Snapshot

class ProjectMetricSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = Snapshot
        fields = ("date", "todo", "doing", "done", "blocked")
        
# ========= User（精简） =========
class UserLiteSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = get_user_model()
        fields = ["id", "username", "email", "first_name", "last_name", "full_name"]

    def get_full_name(self, obj):
        fn = getattr(obj, "get_full_name", None)
        if callable(fn):
            return fn()
        return (getattr(obj, "first_name", "") or "") + (" " if getattr(obj, "last_name", "") else "") + (getattr(obj, "last_name", "") or "")


# ========= TeamMember（写入/管理） =========
class TeamMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMember
        fields = ["id", "team", "user", "role"]
        read_only_fields = ["id"]


# ========= TeamMember（只读展示，带嵌套 user） =========
class TeamMemberLiteSerializer(serializers.ModelSerializer):
    user = UserLiteSerializer(read_only=True)

    class Meta:
        model = TeamMember
        fields = ["id", "user", "role"]


# ========= Team =========
class TeamSerializer(serializers.ModelSerializer):
    members = serializers.SerializerMethodField()

    class Meta:
        model = Team
        fields = ["id", "name", "owner", "source", "source_ref", "created_at", "members"]
        read_only_fields = ["id", "created_at", "source", "source_ref"]

    def get_members(self, obj):
        # 兼容 related_name='members' 或默认 teammember_set
        if hasattr(obj, "members"):
            qs = obj.members.select_related("user").all()
        elif hasattr(obj, "teammember_set"):
            qs = obj.teammember_set.select_related("user").all()
        else:
            return []
        return TeamMemberLiteSerializer(qs, many=True).data


# ========= Project =========
class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["id", "team", "name", "status", "owner", "start_at", "due_at", "created_at"]
        read_only_fields = ["id", "created_at"]


# ========= Task =========
class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = [
            "id", "project", "assignee", "title", "desc", "status", "priority",
            "due_at", "progress_pct", "tags", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


# ========= ProgressUpdate（创建时同步任务进度） =========
class ProgressUpdateCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProgressUpdate
        fields = ["id", "task", "author", "percent", "blockers", "content", "created_at"]
        read_only_fields = ["id", "created_at"]

    def create(self, validated_data):
        obj = super().create(validated_data)
        # 若你的模型里已有 apply_to_task()，这里也会自动调用
        if hasattr(obj, "apply_to_task") and callable(obj.apply_to_task):
            obj.apply_to_task()
        else:
            # 兜底：把当前进度写回 Task
            task = getattr(obj, "task", None)
            if task:
                try:
                    if hasattr(task, "progress_pct"):
                        task.progress_pct = obj.percent
                        task.save(update_fields=["progress_pct"])
                    elif hasattr(task, "percent"):
                        task.percent = obj.percent
                        task.save(update_fields=["percent"])
                except Exception:
                    pass
        return obj


# ========= Meeting =========
class MeetingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meeting
        fields = [
            "id", "team", "project", "title", "start_at", "end_at",
            "room_slug", "recorded", "notes", "created_at",
        ]
        read_only_fields = ["id", "room_slug", "created_at"]

