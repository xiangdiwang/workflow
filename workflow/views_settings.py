# filename: workflow/views_settings.py
from __future__ import annotations

from datetime import time
from typing import Any, Dict

from django.utils.dateparse import parse_time

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response
from rest_framework import status

from .models_daily import DailyConfig
from .models_settings import BrandConfig


def _time_to_hhmm(t: time | None) -> str:
    if not t:
        return ""
    return f"{t.hour:02d}:{t.minute:02d}"


def _parse_hhmm(s: str | None) -> time | None:
    if not s:
        return None
    # 支持 "11:00" / "11:00:00"
    t = parse_time(s)
    return t


def _dump_settings() -> Dict[str, Any]:
    """聚合所有可编辑配置，返回给前端的统一结构。"""
    brand = BrandConfig.get_active()
    daily = DailyConfig.get_active()

    return {
        "brand": {
            "brand_name": brand.brand_name,
            "logo_url": brand.logo_url,
            "theme_primary": brand.theme_primary,
            "theme_accent": brand.theme_accent,
            "extras": brand.extras or {},
        },
        "daily": {
            "plan_cutoff": _time_to_hhmm(daily.plan_cutoff),
            "report_cutoff": _time_to_hhmm(daily.report_cutoff),
            "allow_backfill": bool(daily.allow_backfill),
            "admin_override": bool(daily.admin_override),
        },
    }


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def settings_root(request):
    """
    GET   /api/settings        -> 读取所有设置（任何已登录用户可读）
    PATCH /api/settings        -> 修改设置（仅管理员）
    """
    if request.method == "GET":
        return Response(_dump_settings())

    # PATCH
    # 仅管理员允许修改
    if not IsAdminUser().has_permission(request, view=None):
        return Response({"detail": "You do not have permission to perform this action."}, status=status.HTTP_403_FORBIDDEN)

    data: Dict[str, Any] = request.data or {}
    changed = False

    # ---- Brand ----
    if "brand" in data and isinstance(data["brand"], dict):
        brand_payload = data["brand"]
        brand = BrandConfig.get_active()

        if "brand_name" in brand_payload:
            brand.brand_name = str(brand_payload.get("brand_name") or brand.brand_name)
            changed = True
        if "logo_url" in brand_payload:
            brand.logo_url = str(brand_payload.get("logo_url") or "")
            changed = True
        if "theme_primary" in brand_payload:
            brand.theme_primary = str(brand_payload.get("theme_primary") or brand.theme_primary)
            changed = True
        if "theme_accent" in brand_payload:
            brand.theme_accent = str(brand_payload.get("theme_accent") or brand.theme_accent)
            changed = True
        if "extras" in brand_payload and isinstance(brand_payload["extras"], dict):
            brand.extras = brand_payload["extras"]
            changed = True

        if changed:
            brand.save()

    # ---- Daily ----
    if "daily" in data and isinstance(data["daily"], dict):
        daily_payload = data["daily"]
        daily = DailyConfig.get_active()

        if "plan_cutoff" in daily_payload:
            t = _parse_hhmm(daily_payload.get("plan_cutoff"))
            if t is None:
                return Response({"detail": "Invalid plan_cutoff (expect HH:mm)."}, status=status.HTTP_400_BAD_REQUEST)
            daily.plan_cutoff = t
            changed = True

        if "report_cutoff" in daily_payload:
            t = _parse_hhmm(daily_payload.get("report_cutoff"))
            if t is None:
                return Response({"detail": "Invalid report_cutoff (expect HH:mm)."}, status=status.HTTP_400_BAD_REQUEST)
            daily.report_cutoff = t
            changed = True

        if "allow_backfill" in daily_payload:
            daily.allow_backfill = bool(daily_payload.get("allow_backfill"))
            changed = True

        if "admin_override" in daily_payload:
            daily.admin_override = bool(daily_payload.get("admin_override"))
            changed = True

        if changed:
            daily.save()

    return Response(_dump_settings(), status=status.HTTP_200_OK)
