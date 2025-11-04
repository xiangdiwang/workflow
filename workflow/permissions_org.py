# filename: workflow/permissions_org.py
from rest_framework.permissions import BasePermission, SAFE_METHODS
from workflow.services.org import can_manage_user

class IsOrgAdmin(BasePermission):
    """
    组织管理员：is_superuser 或 is_staff（可按需改成权限标志/Group）
    """
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and (u.is_superuser or u.is_staff))

class IsDeptManagerForObject(BasePermission):
    """
    经理只能操作自己辖内成员的对象。要求对象上有 obj.user 字段。
    """
    def has_object_permission(self, request, view, obj):
        # 只限制非安全方法或审批场景
        if request.method in SAFE_METHODS:
            return True
        u = request.user
        if not (u and u.is_authenticated):
            return False
        return can_manage_user(u, getattr(obj, "user", None))
