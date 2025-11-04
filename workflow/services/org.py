# filename: workflow/services/org.py
from collections import deque
from typing import Set, List, Iterable
from django.contrib.auth import get_user_model
from workflow.models_org import Department, DepartmentMember

User = get_user_model()

def get_user_primary_department(user) -> Department | None:
    m = DepartmentMember.objects.filter(user=user, is_primary=True).select_related("department").first()
    return m.department if m else None

def get_all_subdept_ids(root: Department | None) -> Set[int]:
    if not root:
        return set()
    ids = {root.id}
    q = deque([root])
    while q:
        d = q.popleft()
        for c in d.children.all():
            if c.id not in ids:
                ids.add(c.id); q.append(c)
    return ids

def get_depts_managed_by(user) -> Iterable[Department]:
    direct = Department.objects.filter(manager=user)
    member_mgr = Department.objects.filter(members__user=user, members__role="manager")
    return (direct | member_mgr).distinct()

def get_managed_user_ids(user) -> Set[int]:
    depts = list(get_depts_managed_by(user))
    if not depts:
        return set()
    all_ids: Set[int] = set()
    for d in depts:
        sub_ids = get_all_subdept_ids(d)
        members = DepartmentMember.objects.filter(department_id__in=sub_ids).values_list("user_id", flat=True)
        all_ids.update(members)
    return all_ids

def can_manage_user(manager, target_user) -> bool:
    if getattr(manager, "is_superuser", False) or getattr(manager, "is_staff", False):
        return True
    return target_user.id in get_managed_user_ids(manager)
