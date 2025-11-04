# filename: workflow/serializers_org.py
from django.contrib.auth import get_user_model
from rest_framework import serializers

from workflow.models_org import Department, DepartmentMember

User = get_user_model()


# --------- 小工具：求顶级祖先 + 收集该祖先下的所有部门 ID ---------
def _get_root(dept: Department) -> Department:
    """沿 parent 链一直向上，返回顶级部门对象"""
    while dept and dept.parent_id:
        dept = dept.parent  # type: ignore[attr-defined]
    return dept

def _collect_sub_ids(root: Department) -> list[int]:
    """收集 root 及其所有子部门 id（无依赖第三方树库，简单 BFS）"""
    ids: list[int] = []
    queue: list[Department] = [root]
    while queue:
        node = queue.pop(0)
        ids.append(node.id)
        # 只取 id/parent_id，避免大查询
        children = Department.objects.filter(parent_id=node.id).only("id", "parent_id")
        queue.extend(children)
    return ids


class DepartmentSerializer(serializers.ModelSerializer):
    parent_id = serializers.IntegerField(required=False, allow_null=True)
    manager_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = Department
        fields = [
            "id",
            "name",
            "parent_id",
            "manager_id",
        ]
        read_only_fields = ["id"]

    def create(self, validated_data):
        pid = validated_data.pop("parent_id", None)
        mid = validated_data.pop("manager_id", None)
        if pid is not None:
            validated_data["parent"] = Department.objects.filter(id=pid).first()
        if mid is not None:
            validated_data["manager"] = User.objects.filter(id=mid).first()
        return super().create(validated_data)

    def update(self, instance, validated_data):
        pid_set = "parent_id" in self.initial_data
        mid_set = "manager_id" in self.initial_data
        pid = validated_data.pop("parent_id", None)
        mid = validated_data.pop("manager_id", None)
        if pid_set:
            instance.parent = Department.objects.filter(id=pid).first() if pid else None  # type: ignore[attr-defined]
        if mid_set:
            instance.manager = User.objects.filter(id=mid).first() if mid else None  # type: ignore[attr-defined]
        return super().update(instance, validated_data)


class DepartmentMemberSerializer(serializers.ModelSerializer):
    """
    对前端暴露：
    - id            (成员关系ID)
    - department_id
    - user_id
    - username        (只读)
    - department_name (只读)
    - role: "employee" | "manager"
    规则：同一“顶级单位”(Company级) 下，同一用户只能出现一次（只能有一个角色）。
    """
    user_id = serializers.IntegerField()
    department_id = serializers.IntegerField()
    username = serializers.SerializerMethodField(read_only=True)
    department_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = DepartmentMember
        fields = [
            "id",
            "department_id",
            "user_id",
            "username",
            "department_name",
            "role",
        ]
        read_only_fields = ["id", "username", "department_name"]

    # 展示字段
    def get_username(self, obj: DepartmentMember) -> str:
        return getattr(obj.user, "username", "") if getattr(obj, "user_id", None) else ""

    def get_department_name(self, obj: DepartmentMember) -> str:
        return getattr(obj.department, "name", "") if getattr(obj, "department_id", None) else ""

    # 基本校验
    def validate_role(self, v: str):
        v = (v or "").strip().lower()
        if v not in ("employee", "manager"):
            raise serializers.ValidationError("role must be 'employee' or 'manager'")
        return v

    def validate(self, attrs):
        """
        业务约束：
        - 在同一顶级单位（包含其所有下属部门）里，同一 user 不能重复出现。
        - 允许在不同顶级单位分别拥有角色。
        """
        # 获取目标部门/用户（create 情况）或实例上的现值（update 情况）
        dept_id = attrs.get("department_id") or getattr(self.instance, "department_id", None)
        user_id = attrs.get("user_id") or getattr(self.instance, "user_id", None)

        if dept_id and user_id:
            dept = Department.objects.filter(id=dept_id).first()
            if dept:
                root = _get_root(dept)
                scope_ids = _collect_sub_ids(root)

                qs = DepartmentMember.objects.filter(department_id__in=scope_ids, user_id=user_id)
                if self.instance is not None:
                    qs = qs.exclude(pk=self.instance.pk)

                if qs.exists():
                    raise serializers.ValidationError("User already has a role under this top-level unit.")
        return attrs

    # 写操作：映射 *_id 为外键
    def create(self, validated_data):
        uid = validated_data.pop("user_id")
        did = validated_data.pop("department_id")
        validated_data["user"] = User.objects.get(id=uid)
        validated_data["department"] = Department.objects.get(id=did)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        # PATCH 仅允许改 role；忽略 *_id
        validated_data.pop("user_id", None)
        validated_data.pop("department_id", None)
        return super().update(instance, validated_data)
