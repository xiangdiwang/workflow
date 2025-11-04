# -*- coding: utf-8 -*-
"""
Org 适配层：让协作域按你的 Department / DepartmentMember 自动识别成员（含子树）。
可通过 settings.ORG_UNIT_MODEL 与 settings.ORG_ROLE_MODEL 配置实际模型路径。

默认使用邻接表（parent_id）做 BFS；如果你的 Department 模型提供
`get_descendants(include_self=True)`（如 django-mptt / treebeard），会自动走更高效的查询。
"""
from __future__ import annotations
from functools import lru_cache
from typing import List

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist

# 解析配置中的模型路径（例如："workflow.Department" / "workflow.DepartmentMember"）
_ORG_UNIT_MODEL = getattr(settings, "ORG_UNIT_MODEL", "workflow.Department")
_ORG_ROLE_MODEL = getattr(settings, "ORG_ROLE_MODEL", "workflow.DepartmentMember")

OrgUnit = apps.get_model(*_ORG_UNIT_MODEL.split(".", 1))
OrgRole = apps.get_model(*_ORG_ROLE_MODEL.split(".", 1))


@lru_cache(maxsize=2048)
def subtree_ids(unit_id: int) -> List[int]:
    """返回包含自身在内的 Org 子树 id 列表。

    优先调用树库的 `get_descendants`，否则退回到邻接表 BFS。
    使用 lru_cache 做轻量缓存；当 Org 结构有修改时，可在相应信号里失效。
    """
    try:
        unit = OrgUnit.objects.get(id=unit_id)
    except ObjectDoesNotExist:
        return []

    # 优先：树库接口
    if hasattr(unit, "get_descendants"):
        try:
            return list(unit.get_descendants(include_self=True).values_list("id", flat=True))
        except Exception:
            pass  # 回退到邻接表

    # 回退：邻接表 BFS
    ids: List[int] = []
    queue: List[int] = [unit_id]
    while queue:
        cur = queue.pop(0)
        ids.append(cur)
        children = OrgUnit.objects.filter(parent_id=cur).values_list("id", flat=True)
        queue.extend(list(children))
    return ids


def is_org_member(user_id: int, unit_id: int, include_children: bool = True) -> bool:
    """判断用户是否属于指定 Org 单位（可含子树）。"""
    ids = subtree_ids(unit_id) if include_children else [unit_id]
    if not ids:
        return False
    return OrgRole.objects.filter(user_id=user_id, department_id__in=ids).exists()


__all__ = [
    "subtree_ids",
    "is_org_member",
    "OrgUnit",
    "OrgRole",
]