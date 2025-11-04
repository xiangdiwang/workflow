# filename: workflow/mixins_org.py
from rest_framework.permissions import IsAuthenticated
from workflow.services.org import get_managed_user_ids

class OrgScopedQuerysetMixin:
    """
    让 ViewSet/List API 按“我能管理的用户”范围过滤。
    使用条件：模型包含 user 外键；视图里定义 .queryset 基本集。
    """
    org_scope_field = "user_id"  # 可按需改为 "applicant_id" 等

    def get_queryset(self):
        qs = super().get_queryset()
        u = self.request.user
        if not (u and u.is_authenticated):
            return qs.none()
        # 超管/Staff：全量
        if u.is_superuser or u.is_staff:
            return qs
        # 经理：仅辖内成员
        ids = list(get_managed_user_ids(u))
        if not ids:
            return qs.none()
        return qs.filter(**{self.org_scope_field + "__in": ids})
