from __future__ import annotations

from datetime import date as date_cls, time as time_cls
from typing import Optional

from django.utils import timezone
from django.db import transaction

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response

from .models import DailyPlan, DailyReport, DailyStatus
from .models_daily import DailyConfig   # ✅ 从 models_daily 导入（避免与 models_settings 冲突）
from .serializers_daily import DailyPlanSerializer, DailyReportSerializer


# ---------- 权限/工具 ----------

def _is_manager(user) -> bool:
    """审批权限：超级用户/Staff 或在 Managers/Manager 组。"""
    if not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    try:
        return user.groups.filter(name__in=["Managers", "Manager"]).exists()
    except Exception:
        return False


def _parse_req_date(s: Optional[str]) -> date_cls:
    """解析 ?date=YYYY-MM-DD；空则今天（本地）"""
    if not s:
        return timezone.localdate()
    return date_cls.fromisoformat(s)


def _get_cutoff(cfg, kind: str):
    """
    兼容两种命名：
    - 新：plan_cutoff_time / report_cutoff_time
    - 旧：plan_cutoff / report_cutoff
    返回一个 datetime.time
    """
    if kind == "plan":
        return getattr(cfg, "plan_cutoff_time", getattr(cfg, "plan_cutoff"))
    return getattr(cfg, "report_cutoff_time", getattr(cfg, "report_cutoff"))


def _can_edit_for(user, target_date: date_cls, kind: str) -> bool:
    """
    根据配置判断某一天的 plan/report 是否可编辑
    kind = "plan" | "report"
    """
    cfg = DailyConfig.get_active()
    now = timezone.localtime()
    today = now.date()

    # 管理员忽略截点
    if (user.is_staff or getattr(user, "is_superuser", False)) and getattr(cfg, "admin_override", False):
        return True

    # 历史补交
    if target_date < today and not getattr(cfg, "allow_backfill", False):
        return False

    # 截止时间（仅当天受截止控制）
    cutoff = _get_cutoff(cfg, kind)
    if target_date == today and cutoff and now.time() > cutoff:
        return False

    return True


def _cutoff_payload() -> dict:
    cfg = DailyConfig.get_active()
    plan = _get_cutoff(cfg, "plan")
    report = _get_cutoff(cfg, "report")
    return {
        "plan": plan.strftime("%H:%M") if plan else None,
        "report": report.strftime("%H:%M") if report else None,
    }


# ---------- 汇总 & 待审批 ----------

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def today_summary(request):
    """
    GET /api/daily/today/summary[?date=YYYY-MM-DD]
    返回指定日期（默认今天）的 plan/report；并返回可编辑性
    """
    user = request.user
    req_date = _parse_req_date(request.GET.get("date"))
    cfg = DailyConfig.get_active()

    plan = DailyPlan.objects.filter(user=user, date=req_date).first()
    report = DailyReport.objects.filter(user=user, date=req_date).first()

    return Response({
        "date": req_date.isoformat(),
        "plan": DailyPlanSerializer(plan).data if plan else None,
        "report": DailyReportSerializer(report).data if report else None,
        "cutoff": _cutoff_payload(),
        "can_edit_plan": _can_edit_for(user, req_date, "plan"),
        "can_edit_report": _can_edit_for(user, req_date, "report"),
        "config": {
            "allow_backfill": getattr(cfg, "allow_backfill", False),
            "admin_override": getattr(cfg, "admin_override", False),
        }
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def pending_review_count(request):
    """
    GET /api/daily/pending_review_count
    经理/管理员：返回待审批（SUBMITTED）的数量；其他人恒 0。
    """
    if not _is_manager(request.user):
        return Response({"count": 0})

    cnt = (
        DailyPlan.objects.filter(status=DailyStatus.SUBMITTED).count()
        + DailyReport.objects.filter(status=DailyStatus.SUBMITTED).count()
    )
    return Response({"count": cnt})


# ---------- Daily 配置管理 ----------

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def daily_config_get(request):
    cfg = DailyConfig.get_active()
    plan = _get_cutoff(cfg, "plan")
    report = _get_cutoff(cfg, "report")
    return Response({
        "plan_cutoff": plan.strftime("%H:%M") if plan else None,
        "report_cutoff": report.strftime("%H:%M") if report else None,
        "allow_backfill": getattr(cfg, "allow_backfill", False),
        "admin_override": getattr(cfg, "admin_override", False),
    })


@api_view(["PATCH"])
@permission_classes([IsAuthenticated, IsAdminUser])
def daily_config_update(request):
    cfg = DailyConfig.get_active()

    if "plan_cutoff" in request.data:
        hh, mm = map(int, str(request.data["plan_cutoff"]).split(":"))
        if hasattr(cfg, "plan_cutoff_time"):
            cfg.plan_cutoff_time = time_cls(hh, mm)
        elif hasattr(cfg, "plan_cutoff"):
            cfg.plan_cutoff = time_cls(hh, mm)

    if "report_cutoff" in request.data:
        hh, mm = map(int, str(request.data["report_cutoff"]).split(":"))
        if hasattr(cfg, "report_cutoff_time"):
            cfg.report_cutoff_time = time_cls(hh, mm)
        elif hasattr(cfg, "report_cutoff"):
            cfg.report_cutoff = time_cls(hh, mm)

    if "allow_backfill" in request.data:
        cfg.allow_backfill = bool(request.data["allow_backfill"])
    if "admin_override" in request.data:
        cfg.admin_override = bool(request.data["admin_override"])

    cfg.save()
    return Response({"detail": "updated"})


# ---------- 早报：创建/更新、提交、审批、打回 ----------

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def plan_upsert(request):
    """
    POST /api/daily/plans/
    body: { date: 'YYYY-MM-DD', content: '...' }
    """
    user = request.user
    d = _parse_req_date(request.data.get("date"))

    if not _can_edit_for(user, d, "plan"):
        return Response({"detail": "Plan not editable."}, status=400)

    content = (request.data.get("content") or "").strip()

    with transaction.atomic():
        obj, created = DailyPlan.objects.select_for_update().get_or_create(
            user=user, date=d, defaults={"content": content}
        )
        if not created:
            if obj.status in [DailyStatus.APPROVED, DailyStatus.REJECTED]:
                return Response(
                    {"detail": "Plan has been finalized and cannot be edited."},
                    status=400,
                )
            obj.content = content
            obj.save(update_fields=["content", "updated_at"])

    return Response(DailyPlanSerializer(obj).data, status=200)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def plan_submit(request, pk: int):
    try:
        obj = DailyPlan.objects.get(pk=pk, user=request.user)
    except DailyPlan.DoesNotExist:
        return Response({"detail": "Plan not found."}, status=404)

    if not _can_edit_for(request.user, obj.date, "plan"):
        return Response({"detail": "Plan not editable."}, status=400)
    if obj.status != DailyStatus.DRAFT:
        return Response({"detail": "Only draft can be submitted."}, status=400)

    obj.status = DailyStatus.SUBMITTED
    obj.save(update_fields=["status", "updated_at"])
    return Response(DailyPlanSerializer(obj).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def plan_approve(request, pk: int):
    if not _is_manager(request.user):
        return Response({"detail": "Forbidden."}, status=403)

    try:
        obj = DailyPlan.objects.get(pk=pk)
    except DailyPlan.DoesNotExist:
        return Response({"detail": "Plan not found."}, status=404)

    if obj.status != DailyStatus.SUBMITTED:
        return Response({"detail": "Only submitted plan can be approved."}, status=400)

    obj.status = DailyStatus.APPROVED
    obj.save(update_fields=["status", "updated_at"])
    return Response(DailyPlanSerializer(obj).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def plan_reject(request, pk: int):
    if not _is_manager(request.user):
        return Response({"detail": "Forbidden."}, status=403)

    try:
        obj = DailyPlan.objects.get(pk=pk)
    except DailyPlan.DoesNotExist:
        return Response({"detail": "Plan not found."}, status=404)

    if obj.status != DailyStatus.SUBMITTED:
        return Response({"detail": "Only submitted plan can be rejected."}, status=400)

    obj.status = DailyStatus.REJECTED
    obj.save(update_fields=["status", "updated_at"])
    return Response(DailyPlanSerializer(obj).data)


# ---------- 晚报：创建/更新、提交、审批、打回 ----------

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def report_upsert(request):
    """
    POST /api/daily/reports/
    body: { date: 'YYYY-MM-DD', content: '...', is_qualified: bool, score: int|null }
    """
    user = request.user
    d = _parse_req_date(request.data.get("date"))

    if not _can_edit_for(user, d, "report"):
        return Response({"detail": "Report not editable."}, status=400)

    content = (request.data.get("content") or "").strip()
    is_qualified = bool(request.data.get("is_qualified", False))
    score = request.data.get("score", None)

    with transaction.atomic():
        obj, created = DailyReport.objects.select_for_update().get_or_create(
            user=user,
            date=d,
            defaults={"content": content, "is_qualified": is_qualified, "score": score},
        )
        if not created:
            if obj.status in [DailyStatus.APPROVED, DailyStatus.REJECTED]:
                return Response(
                    {"detail": "Report has been finalized and cannot be edited."},
                    status=400,
                )
            obj.content = content
            obj.is_qualified = is_qualified
            obj.score = score
            obj.save(update_fields=["content", "is_qualified", "score", "updated_at"])

    return Response(DailyReportSerializer(obj).data, status=200)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def report_submit(request, pk: int):
    try:
        obj = DailyReport.objects.get(pk=pk, user=request.user)
    except DailyReport.DoesNotExist:
        return Response({"detail": "Report not found."}, status=404)

    if not _can_edit_for(request.user, obj.date, "report"):
        return Response({"detail": "Report not editable."}, status=400)
    if obj.status != DailyStatus.DRAFT:
        return Response({"detail": "Only draft can be submitted."}, status=400)

    obj.status = DailyStatus.SUBMITTED
    obj.save(update_fields=["status", "updated_at"])
    return Response(DailyReportSerializer(obj).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def report_approve(request, pk: int):
    if not _is_manager(request.user):
        return Response({"detail": "Forbidden."}, status=403)

    try:
        obj = DailyReport.objects.get(pk=pk)
    except DailyReport.DoesNotExist:
        return Response({"detail": "Report not found."}, status=404)

    if obj.status != DailyStatus.SUBMITTED:
        return Response({"detail": "Only submitted report can be approved."}, status=400)

    if "is_qualified" in request.data:
        obj.is_qualified = bool(request.data.get("is_qualified"))
    if "score" in request.data:
        obj.score = request.data.get("score")

    obj.status = DailyStatus.APPROVED
    obj.save(update_fields=["status", "is_qualified", "score", "updated_at"])
    return Response(DailyReportSerializer(obj).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def report_reject(request, pk: int):
    if not _is_manager(request.user):
        return Response({"detail": "Forbidden."}, status=403)

    try:
        obj = DailyReport.objects.get(pk=pk)
    except DailyReport.DoesNotExist:
        return Response({"detail": "Report not found."}, status=404)

    if obj.status != DailyStatus.SUBMITTED:
        return Response({"detail": "Only submitted report can be rejected."}, status=400)

    obj.status = DailyStatus.REJECTED
    obj.save(update_fields=["status", "updated_at"])
    return Response(DailyReportSerializer(obj).data)






