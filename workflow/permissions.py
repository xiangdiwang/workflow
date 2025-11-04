# -*- coding: utf-8 -*-
from rest_framework.permissions import BasePermission, SAFE_METHODS
from django.conf import settings

# === 你原有的权限：申请审批 ===
class IsApplicantOrApproverOrAdmin(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.user.is_superuser:
            return True
        if getattr(obj, "applicant_id", None) == request.user.id:
            return True
        try:
            return obj.river.status.is_approval_required(request.user)
        except Exception:
            try:
                return bool(obj.river.status.next_states(user=request.user))
            except Exception:
                return False


# === 你原有的权限：公告发布 ===
def _is_publisher(user):
    """检查用户是否有公告发布权限"""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    allowed = getattr(settings, "ANNOUNCEMENT_PUBLISHER_GROUPS", [])
    if not allowed:
        return False
    return user.groups.filter(name__in=allowed).exists()


class IsAnnouncementPublisherOrReadOnly(BasePermission):
    def has_permission(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return request.user.is_authenticated
        return _is_publisher(request.user)

    def has_object_permission(self, request, view, obj):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return request.user.is_authenticated
        return _is_publisher(request.user)


# === 新增：Goals 权限（领导/管理员可写，其他人只读） ===
def _is_goal_manager(user):
    """
    判断是否具备 Goals 写入权限：
    - 超管 / staff
    - 具备布尔标记 is_manager / is_department_leader（如果你的 User 上有这些字段）
    - 属于 settings.GOALS_MANAGER_GROUPS 指定的组（如未配置，则回退常见组名）
    """
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    if getattr(user, "is_manager", False) or getattr(user, "is_department_leader", False):
        return True
    try:
        allowed = getattr(settings, "GOALS_MANAGER_GROUPS", None)
        if allowed:
            return user.groups.filter(name__in=allowed).exists()
        return user.groups.filter(name__in=["DeptLeader", "DepartmentManager", "Manager"]).exists()
    except Exception:
        return False


class IsGoalManagerOrReadOnly(BasePermission):
    """
    读（GET/HEAD/OPTIONS）：登录即可
    写（POST/PATCH/DELETE）：仅 _is_goal_manager(user) 为真
    如果对象/用户有 team/department 字段，写操作要求“同部门”（管理员除外）
    """
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return request.user.is_authenticated
        return _is_goal_manager(request.user)

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return request.user.is_authenticated

        user = request.user
        if not _is_goal_manager(user):
            return False

        # 管理员不受部门限制
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True

        # 同部门校验（若两边都有相关字段才检查）
        for fld in ("team_id", "department_id", "dept_id"):
            if hasattr(obj, fld) and hasattr(user, fld) and getattr(user, fld):
                return getattr(obj, fld) == getattr(user, fld)
        return True



