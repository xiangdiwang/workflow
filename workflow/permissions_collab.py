from rest_framework.permissions import BasePermission
from .models_collab import TeamMember, Team

# 尝试加载 org_adapter；失败则降级为 None
try:
    from . import org_adapter  # type: ignore
except Exception:  # pragma: no cover
    org_adapter = None  # 动态降级


class IsTeamMember(BasePermission):
    """要求用户属于资源所在 Team（TeamMember 或绑定 Org 的成员）。"""

    def _extract_team_id(self, obj):
        team_id = getattr(obj, "team_id", None)
        if team_id is None and hasattr(obj, "project_id"):
            try:
                team_id = obj.project.team_id
            except Exception:
                team_id = None
        return team_id

    def has_object_permission(self, request, view, obj):
        user = request.user
        team_id = self._extract_team_id(obj)
        if not team_id:
            return False

        # 先看显式 TeamMember
        if TeamMember.objects.filter(team_id=team_id, user=user).exists():
            return True

        # 若 Team 绑定 Org，且 org_adapter 可用，则走 Org 适配层
        try:
            t = Team.objects.only("id", "source", "source_ref").get(id=team_id)
            if t.source == "org" and t.source_ref and org_adapter:
                return org_adapter.is_org_member(user.id, t.source_ref, include_children=True)
        except Team.DoesNotExist:
            pass
        except Exception:
            # 适配层异常时的保守降级：不放行
            return False

        return False

    def has_permission(self, request, view):
        # 列表/创建：放宽到登录，细粒度在对象级
        return request.user and request.user.is_authenticated