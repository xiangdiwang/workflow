# -*- coding: utf-8 -*-
from django.db import models
from django.conf import settings
from rest_framework import viewsets
from rest_framework.response import Response
from rest_framework.decorators import action

from .models_home import Goal
from .serializers_goals import GoalSerializer
from .permissions import IsGoalManagerOrReadOnly

class GoalViewSet(viewsets.ModelViewSet):
    serializer_class = GoalSerializer
    permission_classes = [IsGoalManagerOrReadOnly]

    def get_queryset(self):
        qs = Goal.objects.all()
        user = self.request.user

        # 判断是否“管理者”
        is_manager = (
            getattr(user, "is_superuser", False) or
            getattr(user, "is_staff", False) or
            getattr(user, "is_manager", False) or
            getattr(user, "is_department_leader", False)
        )
        try:
            allowed = getattr(settings, "GOALS_MANAGER_GROUPS", None)
            if allowed:
                is_manager = is_manager or user.groups.filter(name__in=allowed).exists()
            else:
                is_manager = is_manager or user.groups.filter(
                    name__in=["DeptLeader", "DepartmentManager", "Manager"]
                ).exists()
        except Exception:
            pass

        # 非管理者：只看本部门/本人（按模型字段自动兼容）
        if not is_manager:
            if hasattr(Goal, "team"):
                qs = qs.filter(team=getattr(user, "team", None))
            elif hasattr(Goal, "department"):
                qs = qs.filter(department=getattr(user, "department", None))
            elif hasattr(Goal, "owner"):
                qs = qs.filter(owner=user)

        # 过滤
        status = self.request.query_params.get("status")
        if status and hasattr(Goal, "status"):
            qs = qs.filter(status=status)

        q = self.request.query_params.get("q")
        if q:
            cond = models.Q(title__icontains=q)
            if hasattr(Goal, "description"):
                cond |= models.Q(description__icontains=q)
            qs = qs.filter(cond)

        # 排序（存在则覆盖）
        order = []
        if hasattr(Goal, "priority"):
            order.append("priority")
        for f in ("due_date", "due", "due_at", "deadline"):
            if hasattr(Goal, f):
                order.append(f)
                break
        if hasattr(Goal, "updated_at"):
            order.append("-updated_at")
        order.append("-pk")
        return qs.order_by(*order)

    @action(detail=False, methods=["get"], url_path="stats")
    def stats(self, request):
        qs = self.get_queryset()
        total = qs.count()
        done = qs.filter(status="done").count() if hasattr(Goal, "status") else 0
        blocked = qs.filter(status="blocked").count() if hasattr(Goal, "status") else 0
        return Response({"total": total, "done": done, "blocked": blocked})
