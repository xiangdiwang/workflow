from typing import Dict, Any
from django.contrib.auth import get_user_model
from rest_framework import serializers
import os

User = get_user_model()

def _pick_avatar_file(u):
    # 兼容多种关系
    if hasattr(u, "avatar") and getattr(u, "avatar"):
        return u.avatar
    for rel in ("employee_static_profile", "employeestaticprofile",
                "static_profile", "staticprofile", "profile"):
        p = getattr(u, rel, None)
        if p and hasattr(p, "avatar") and getattr(p, "avatar"):
            return p.avatar
    return None

class MeUserSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "display_name", "avatar_url"]

    def get_display_name(self, obj: User) -> str:
        name = f"{obj.first_name or ''}{obj.last_name or ''}".strip()
        return name or obj.username

    def get_avatar_url(self, obj: User):
        request = self.context.get("request")
        file = _pick_avatar_file(obj)
        if not file:
            return None
        try:
            if hasattr(file, "path") and not os.path.exists(file.path):
                return None
        except Exception:
            pass
        url = file.url if hasattr(file, "url") else str(file)
        return request.build_absolute_uri(url) if request else url

class MeSerializer(serializers.Serializer):
    user = MeUserSerializer()
    roles = serializers.ListField(child=serializers.CharField())
    permissions = serializers.DictField(child=serializers.BooleanField())

    @staticmethod
    def build_permissions(user: User) -> Dict[str, bool]:
        is_admin = bool(getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))
        in_groups = lambda names: user.groups.filter(name__in=names).exists()
        is_manager = in_groups(["Manager", "Managers"])
        is_hr = in_groups(["HR", "HumanResource", "Human Resources"])
        can_publish_survey = is_admin or is_hr
        can_approve_daily = is_admin or is_manager
        return {
            "is_admin": is_admin,
            "is_manager": is_manager,
            "is_hr": is_hr,
            "can_publish_survey": can_publish_survey,
            "can_approve_daily": can_approve_daily,
        }

    @staticmethod
    def build_roles(user: User) -> list[str]:
        roles = []
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            roles.append("Admin")
        if user.groups.filter(name__in=["Manager", "Managers"]).exists():
            roles.append("Manager")
        if user.groups.filter(name__in=["HR", "HumanResource", "Human Resources"]).exists():
            roles.append("HR")
        if not roles:
            roles.append("Staff")
        return roles

    @classmethod
    def from_user(cls, user: User, request=None) -> "MeSerializer":
        payload: Dict[str, Any] = {
            "user": MeUserSerializer(user, context={"request": request}).data,
            "roles": cls.build_roles(user),
            "permissions": cls.build_permissions(user),
        }
        return cls(payload)

