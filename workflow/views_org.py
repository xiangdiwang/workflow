# filename: workflow/views_org.py
from typing import List

from django.contrib.auth import get_user_model
from django.http import Http404
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from workflow.models_org import Department, DepartmentMember
from workflow.serializers_org import DepartmentSerializer, DepartmentMemberSerializer
from workflow.permissions_org import IsOrgAdmin  # 若没有可暂时改为 IsAuthenticated

User = get_user_model()


# --------- 小工具：求顶级祖先 + 收集该祖先下的所有部门 ID ---------
def _get_root(dept: Department) -> Department:
    """沿 parent 链一直向上，返回顶级部门对象"""
    while dept and dept.parent_id:
        dept = dept.parent  # type: ignore[attr-defined]
    return dept


def _collect_sub_ids(root: Department) -> list[int]:
    """收集 root 及其所有子部门 id（无第三方树库时的简易 BFS 实现）"""
    ids: list[int] = []
    queue: list[Department] = [root]
    while queue:
        node = queue.pop(0)
        ids.append(node.id)
        children = Department.objects.filter(parent_id=node.id).only("id", "parent_id")
        queue.extend(children)
    return ids


class DepartmentViewSet(viewsets.ModelViewSet):
    """
    组织管理员可 CRUD 部门。支持获取部门树。
    /api/org/departments/
    """
    queryset = Department.objects.all().select_related("parent", "manager")
    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated, IsOrgAdmin]

    @action(detail=False, methods=["get"])
    def tree(self, request):
        """
        返回简单树结构：[{id,name,parent_id,children:[...]}]
        """
        nodes = list(self.get_queryset().values("id", "name", "parent_id"))
        by_id = {n["id"]: {**n, "children": []} for n in nodes}
        roots: List[dict] = []
        for n in by_id.values():
            pid = n["parent_id"]
            if pid and pid in by_id:
                by_id[pid]["children"].append(n)
            else:
                roots.append(n)
        return Response(roots)


class DepartmentMemberViewSet(viewsets.ModelViewSet):
    """
    部门成员：
    - GET    /api/org/departments/<dept_id>/members/              -> list_by_department
    - POST   /api/org/departments/<dept_id>/members/              -> create_in_department  (body: {user_id, role})
    - DELETE /api/org/departments/<dept_id>/members/<user_id>/    -> destroy_in_department
    - PATCH  /api/org/departments/members/<pk>/                   -> partial_update (body: {role})
    同时保留 /api/org/department-members/ 的标准路由（便于后台管理）。
    """
    queryset = (
        DepartmentMember.objects
        .select_related("user", "department")
        .all()
    )
    serializer_class = DepartmentMemberSerializer
    permission_classes = [IsAuthenticated, IsOrgAdmin]

    # ---- 标准 /api/org/department-members/ 路由可直接使用基类的 list/create/destroy/partial_update ----

    # ---- 适配前端所用的 RESTful 路由（在 urls 里把相应路径指到这些方法）----
    def _get_dept(self, dept_id: int) -> Department:
        dept = Department.objects.filter(id=dept_id).first()
        if not dept:
            raise Http404("Department not found")
        return dept

    def _get_user(self, user_id: int) -> User:
        u = User.objects.filter(id=user_id).first()
        if not u:
            raise Http404("User not found")
        return u

    @action(detail=False, methods=["get"], url_path=r"by-dept/(?P<dept_id>\d+)")
    def by_dept(self, request, dept_id: int):
        """
        备用：GET /api/org/department-members/by-dept/{dept_id}
        """
        dept = self._get_dept(int(dept_id))
        qs = self.get_queryset().filter(department=dept)
        ser = self.get_serializer(qs, many=True)
        return Response(ser.data)

    # 兼容：GET /api/org/departments/{dept_id}/members/
    def list_by_department(self, request, dept_id: int, *args, **kwargs):
        dept = self._get_dept(int(dept_id))
        qs = self.get_queryset().filter(department=dept)
        ser = self.get_serializer(qs, many=True)
        return Response(ser.data)

    # 兼容：POST /api/org/departments/{dept_id}/members/
    def create_in_department(self, request, dept_id: int, *args, **kwargs):
        dept = self._get_dept(int(dept_id))
        data = request.data.copy()
        data["department_id"] = dept.id
        ser = self.get_serializer(data=data)
        ser.is_valid(raise_exception=True)
        instance = ser.save()
        out = self.get_serializer(instance).data
        return Response(out, status=status.HTTP_201_CREATED)

    # 兼容：DELETE /api/org/departments/{dept_id}/members/{user_id}/
    def destroy_in_department(self, request, dept_id: int, user_id: int, *args, **kwargs):
        dept = self._get_dept(int(dept_id))
        user = self._get_user(int(user_id))
        rel = self.get_queryset().filter(department=dept, user=user).first()
        if not rel:
            raise Http404("Department member not found")
        rel.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # PATCH /api/org/departments/members/{pk}/  -> 更新 role
    # 直接使用基类 partial_update 即可（serializer 只允许改 role）
    # 前端已按该路径调用：updateDeptMemberRole(memberRelId, role)


@api_view(["GET"])
@permission_classes([IsAuthenticated, IsOrgAdmin])
def department_scope_users(request, pk: int):
    """
    给定部门，返回【该部门所属顶级单位】下**尚未出现**过的活跃用户列表，
    用于“Add Member”候选。
    /api/org/departments/<pk>/scope-users/
    """
    dept = Department.objects.filter(id=pk).first()
    if not dept:
        raise Http404("Department not found")

    # 1) 找到该部门的顶级祖先（Company 级）
    root = _get_root(dept)

    # 2) 收集该顶级单位下的所有（含子层级）部门 id
    sub_ids = _collect_sub_ids(root)

    # 3) 顶级单位下已经出现过的用户（任何子部门里都算“已出现”）
    used_user_ids = DepartmentMember.objects.filter(
        department_id__in=sub_ids
    ).values_list("user_id", flat=True)

    # 4) 候选 = 所有活跃用户 - 已出现的用户
    qs = User.objects.filter(is_active=True).exclude(id__in=used_user_ids).order_by("username")[:200]

    data = [
        {
            "id": u.id,
            "username": u.username,
            "first_name": getattr(u, "first_name", ""),
            "last_name": getattr(u, "last_name", ""),
        }
        for u in qs
    ]
    return Response(data)

