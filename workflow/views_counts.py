# filename: workflow/views_counts.py
from __future__ import annotations
from typing import Optional, Type, Dict, Any
from django.contrib.auth import get_user_model
from django.db.models import QuerySet, Model, ForeignKey
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

User = get_user_model()

def _imp(path: str):
    try:
        m, n = path.rsplit(".", 1)
        return getattr(__import__(m, fromlist=[n]), n)
    except Exception:
        return None

# ---- 自适应导入你的模型（按你项目常见命名优先级）----
Announcement = (
    _imp("workflow.models_ann.Announcement")
    or _imp("workflow.models_notifications.Announcement")
    or _imp("workflow.models.Announcement")
)
AnnouncementReceipt = (
    _imp("workflow.models_ann.AnnouncementReceipt")
    or _imp("workflow.models_notifications.AnnouncementReceipt")
    or _imp("workflow.models.AnnouncementReceipt")
)
Survey = _imp("workflow.models_survey.Survey") or _imp("workflow.models.Survey")
SurveySubmission = (
    _imp("workflow.models_survey.SurveySubmission")
    or _imp("workflow.models.SurveySubmission")
)

# ---- 工具：安全判断字段是否存在 ----
def has_field(model: Type[Model], name: str) -> bool:
    try:
        model._meta.get_field(name)  # type: ignore
        return True
    except Exception:
        return False

# ---- 工具：构造“仅统计已发布/生效项”的过滤条件（尽量不猜测你的字段名）----
def published_filters(model: Optional[Type[Model]]) -> Dict[str, Any]:
    if not model:
        return {}
    now = timezone.now()
    cond: Dict[str, Any] = {}
    if has_field(model, "is_published"):
        cond["is_published"] = True
    if has_field(model, "status"):
        # 常见：status in ('published','active')
        cond["status__in"] = ["published", "active"]
    if has_field(model, "publish_at"):
        cond["publish_at__lte"] = now
    if has_field(model, "start_at"):
        cond["start_at__lte"] = now
    if has_field(model, "end_at"):
        # 仅在有 end_at 时应用 <=
        cond["end_at__gte"] = now
    return cond

# ---- 工具：在 Submission 模型里找到指向 Survey 的外键名 & 指向 User 的外键名 ----
def find_fk_field_to(model_from: Type[Model], model_to: Type[Model]) -> Optional[str]:
    try:
        for f in model_from._meta.get_fields():
            if isinstance(f, ForeignKey) and getattr(f, "remote_field", None) and f.remote_field.model == model_to:
                return f.name
    except Exception:
        pass
    return None

def find_user_field(model_from: Type[Model]) -> Optional[str]:
    # 常见命名：user / owner / respondent / created_by
    candidates = ["user", "respondent", "owner", "created_by"]
    for c in candidates:
        if has_field(model_from, c):
            return c
    # 兜底：找任意指向 User 的 FK
    try:
        for f in model_from._meta.get_fields():
            if isinstance(f, ForeignKey) and getattr(f, "remote_field", None) and f.remote_field.model == User:
                return f.name
    except Exception:
        pass
    return None

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def announcements_unread_count(request):
    """
    我在公告上的未读回执数量 -> {count}
    规则：
      - 若存在 AnnouncementReceipt（含 user + read 字段），直接按回执统计；
      - 同时尽量过滤『仅统计仍生效的公告』（is_published/publish_at/start_at/end_at 等字段自适应）。
    """
    user = request.user
    count = 0

    if AnnouncementReceipt is not None:
        qs: QuerySet = AnnouncementReceipt.objects.filter(**{find_user_field(AnnouncementReceipt) or "user": user})

        # 未读字段名自适应：read / is_read / acknowledged
        if has_field(AnnouncementReceipt, "read"):
            qs = qs.filter(read=False)
        elif has_field(AnnouncementReceipt, "is_read"):
            qs = qs.filter(is_read=False)
        elif has_field(AnnouncementReceipt, "acknowledged"):
            qs = qs.filter(acknowledged=False)

        # 如果回执表上有指向 Announcement 的外键，尽量过滤掉未发布/过期公告
        ann_fk = find_fk_field_to(AnnouncementReceipt, Announcement) if Announcement else None
        if Announcement and ann_fk:
            pub = published_filters(Announcement)
            if pub:
                qs = qs.filter(**{f"{ann_fk}__{k}": v for k, v in pub.items()})

        count = qs.count()

    return Response({"count": int(count)})

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def surveys_pending_count(request):
    """
    对我『可见且我未提交』的问卷数量 -> {count}
    规则：
      - 仅统计『已发布/在有效期内』的问卷（字段名自适应）；
      - 若存在 Submission 表，剔除我已提交的问卷；
      - 看不懂你的可见性字段时，先不做可见性过滤（保证不报错）。
    """
    user = request.user
    count = 0

    if Survey is not None:
        qs: QuerySet = Survey.objects.all()

        # 仅统计已发布/有效期内
        pub = published_filters(Survey)
        if pub:
            qs = qs.filter(**pub)

        # 如有『已下架/删除』标志位，尽量过滤
        if has_field(Survey, "is_deleted"):
            qs = qs.filter(is_deleted=False)
        if has_field(Survey, "disabled"):
            qs = qs.filter(disabled=False)

        # 剔除我已提交
        if SurveySubmission is not None:
            survey_fk = find_fk_field_to(SurveySubmission, Survey) or "survey"
            user_fk = find_user_field(SurveySubmission) or "user"
            submitted_ids = (
                SurveySubmission.objects.filter(**{user_fk: user})
                .values_list(f"{survey_fk}_id", flat=True)
            )
            qs = qs.exclude(id__in=list(submitted_ids))

        count = qs.count()

    return Response({"count": int(count)})

