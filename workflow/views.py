# filename: workflow/views.py
import io, csv
from workflow.services.org import get_managed_user_ids

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, IntegerField, Q
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.http import HttpResponse
from rest_framework import mixins, parsers, permissions, response, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q

from govflow.pagination import SafePageNumberPagination  # ✅ explicit pagination

from .models import (
    Request,
    RequestAttachment,
    RequestAuditLog,
    RequestComment,
    # --- Announcements ---
    Announcement,
    AnnouncementReceipt,
    # --- Surveys ---
    Survey,
    SurveyAnswer,
    SurveyOption,
    SurveyQuestion,
    SurveyResponse,
)
from .serializers import (
    # Requests
    RequestAttachmentSerializer,
    RequestAuditLogSerializer,
    RequestCommentSerializer,
    RequestSerializer,
    # Announcements
    AnnouncementReceiptSerializer,
    AnnouncementSerializer,
    # Surveys
    SurveyDetailSerializer,
    SurveyListSerializer,
    SurveySubmitSerializer,
    SurveyWriteSerializer,
)

# ★ 新增：部门授权与范围过滤
from workflow.services.org import can_manage_user
from workflow.mixins_org import OrgScopedQuerysetMixin

User = get_user_model()


# =========================================================
# Requests
# =========================================================
class RequestViewSet(OrgScopedQuerysetMixin, viewsets.ModelViewSet):
    """
    Requests CRUD + workflow transition endpoints.
    - 列表默认按“我能管理的成员”范围过滤（OrgScopedQuerysetMixin）
      * 超管/staff 可见全量
      * 普通经理仅可见辖内
    """
    serializer_class = RequestSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = SafePageNumberPagination  # ✅ ensure ?page_size works and out-of-range falls back

    # OrgScopedQuerysetMixin 需要指定按哪个外键过滤
    org_scope_field = "applicant_id"

    # Filters & ordering
    filterset_fields = ["status", "applicant_id", "created_at", "category"]
    search_fields = ["title", "payload"]
    ordering_fields = ["created_at", "updated_at", "due_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        qs = Request.objects.all().order_by("-created_at")

        # ✅ 只看“我提交的”：当前用户作为 applicant
        mine = (self.request.query_params.get("mine") or "").lower()
        if mine in ("1", "true", "yes"):
            qs = qs.filter(applicant=self.request.user)

        # ✅ 仅当前可操作
        actionable = self.request.query_params.get("actionable")
        if actionable and actionable.lower() in ("1", "true", "yes"):
            ids = []
            user = self.request.user
            for r in qs:
                try:
                    states = list(r.river.status.get_available_states(as_user=user))
                except Exception:
                    states = list(r.river.status.next_states(user=user))
                if states:
                    ids.append(r.id)
            qs = qs.filter(id__in=ids)

        return qs


    def perform_create(self, serializer):
        # Default due_at if not supplied
        due_at = serializer.validated_data.get("due_at")
        if due_at is None:
            serializer.validated_data["due_at"] = timezone.now() + timedelta(days=7)

        obj = serializer.save(applicant=self.request.user)

        # Write audit log for creation
        label = getattr(obj.status, "label", str(obj.status) or "")
        RequestAuditLog.objects.create(
            request=obj,
            actor=self.request.user,
            src="",
            dest=label,
            comment=f"created: {obj.title}",
        )

    @action(detail=True, methods=["post"], url_path="transition")
    def transition(self, request, pk=None):
        """
        Execute workflow transition.
        Payload:
        - to: target state label (required)
        - note: optional comment (string)
        - assign_must_handler: optional (int user id; null/empty/0 to clear)
        """
        obj = self.get_object()

        # 🔐 部门管理范围检查：只有能管理申请人的经理/管理员才可操作
        if not can_manage_user(request.user, obj.applicant):
            return Response(
                {"detail": "Not allowed to transition this request."},
                status=status.HTTP_403_FORBIDDEN,
            )

        to_label = (request.data.get("to") or "").strip()
        note = (request.data.get("note") or "").strip()
        assign = request.data.get("assign_must_handler", None)  # optional

        if not to_label:
            return Response({"detail": "'to' is required."}, status=400)

        # If a mandatory handler is set, only that user can proceed
        if getattr(obj, "must_handler_id", None) and obj.must_handler_id != request.user.id:
            return Response(
                {"detail": "This request must be handled by the assigned user."},
                status=403,
            )

        # Optional mandatory handler assign/clear (requires permission)
        if assign is not None:
            if not (
                request.user.has_perm("workflow.can_assign_must_handler")
                or request.user.has_perm("requests.can_assign_must_handler")
            ):
                return Response(
                    {"detail": "No permission to assign mandatory handler."},
                    status=403,
                )
            # Clear if empty / None / 0
            if str(assign).strip() in ("", "None", "null", "0"):
                obj.must_handler = None
                obj.save(update_fields=["must_handler"])
            else:
                try:
                    uid = int(assign)
                    User.objects.get(id=uid)
                except Exception:
                    return Response(
                        {"detail": "Assigned user does not exist."}, status=400
                    )
                obj.must_handler_id = uid
                obj.save(update_fields=["must_handler"])

        # Find available next states
        try:
            available_states = list(obj.river.status.get_available_states(as_user=request.user))
        except Exception:
            available_states = list(obj.river.status.next_states(user=request.user))

        labels = [s.label for s in available_states]
        if to_label not in labels:
            return Response(
                {"detail": f"Invalid 'to'. Available: {labels}"},
                status=400,
            )

        from_label = getattr(obj.status, "label", str(obj.status) or "")
        to_state = next(s for s in available_states if s.label == to_label)

        # Proceed (compat across river versions)
        try:
            obj.river.status.approve(as_user=request.user, next_state=to_state)
        except Exception:
            obj.river.status.proceed(user=request.user, next_state=to_state)

        obj.refresh_from_db()

        # Audit log (note can be empty)
        RequestAuditLog.objects.create(
            request=obj,
            actor=request.user,
            src=from_label,
            dest=to_label,
            comment=note,
        )

        # If reached a terminal label, set closed_at
        terminal_labels = {"Approved", "Rejected", "Completed", "Closed", "Done"}
        try:
            cur = getattr(obj.status, "label", str(obj.status) or "")
            if cur in terminal_labels and not getattr(obj, "closed_at", None):
                obj.closed_at = timezone.now()
                obj.save(update_fields=["closed_at"])
        except Exception:
            pass

        return Response(RequestSerializer(obj, context={"request": request}).data)

    # ✅ 兼容前端：/api/requests/{id}/transit/ 别名
    @action(detail=True, methods=["post"], url_path="transit")
    def transit_alias(self, request, pk=None):
        return self.transition(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="audits")
    def audits(self, request, pk=None):
        obj = self.get_object()
        qs = obj.audit_logs.order_by("-created_at")
        page = self.paginate_queryset(qs)
        ser = RequestAuditLogSerializer(page or qs, many=True, context={"request": request})
        if page is not None:
            return self.get_paginated_response(ser.data)
        return Response(ser.data)

   # ✅ 经理收件箱：/api/requests/inbox/manager/
@action(detail=False, methods=["get"], url_path="inbox/manager")
def manager_inbox(self, request):
    ids = set(get_managed_user_ids(request.user))
    qs = Request.objects.all().select_related("applicant").order_by("-created_at")
    if ids:
        qs = qs.filter(applicant_id__in=ids)
    else:
        # 无辖内成员时，只返回自己提交的（避免泄露）
        qs = qs.filter(applicant=request.user)

    rows = []
    for o in qs[:500]:
        rows.append({
            "id": o.id,
            "title": o.title,
            # 👇 把头像一起返回（字段名与前端一致：avatar_url）
            "applicant": {
                "id": o.applicant_id,
                "username": getattr(o.applicant, "username", ""),
                "avatar_url": getattr(o.applicant, "avatar_url", "") or None,
            } if o.applicant_id else None,
            "department_name": getattr(getattr(o.applicant, "department", None), "name", ""),
            "status_label": getattr(o.status, "label", str(getattr(o, "status", ""))),
            # 👇 把 due_at 也返回，前端才会显示日期
            "due_at": getattr(o, "due_at", None),
            "created_at": o.created_at,
        })
    return Response(rows)



# --- Child base for request subresources ---
class RequestChildBaseViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = (parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser)

    def initial(self, request, *args, **kwargs):
        self.request_obj = get_object_or_404(Request, pk=kwargs.get("request_pk"))
        return super().initial(request, *args, **kwargs)


# Comments
class RequestCommentViewSet(RequestChildBaseViewSet):
    serializer_class = RequestCommentSerializer

    def get_queryset(self):
        return self.request_obj.comments.order_by("-created_at").select_related("author")

    def perform_create(self, serializer):
        obj = serializer.save(request=self.request_obj, author=self.request.user)
        # Audit: store a short preview of the comment
        label = getattr(self.request_obj.status, "label", str(self.request_obj.status) or "")
        content_preview = (obj.content or "").strip()
        if len(content_preview) > 200:
            content_preview = content_preview[:200] + "…"
        RequestAuditLog.objects.create(
            request=self.request_obj,
            actor=self.request.user,
            src=label,
            dest=label,
            comment=f"comment: {content_preview}",
        )


# Attachments
class RequestAttachmentViewSet(RequestChildBaseViewSet):
    serializer_class = RequestAttachmentSerializer

    def get_queryset(self):
        return self.request_obj.attachments.order_by("-created_at").select_related("uploader")

    def perform_create(self, serializer):
        obj = serializer.save(request=self.request_obj, uploader=self.request.user)
        # Audit: record attachment as a markdown link in the timeline
        label = getattr(self.request_obj.status, "label", str(self.request_obj.status) or "")
        try:
            url = obj.file.url  # /media/...
        except Exception:
            url = ""
        name = getattr(obj, "name", "") or (obj.file.name if hasattr(obj, "file") else "")
        link = f"[{name}]({url})" if url else (name or "(attachment)")
        RequestAuditLog.objects.create(
            request=self.request_obj,
            actor=self.request.user,
            src=label,
            dest=label,
            comment=f"attachment: {link}",
        )


# =========================================================
# 🔎 Manager Inbox for Requests（保留只读版本，可选）
# =========================================================
class RequestManagerViewSet(OrgScopedQuerysetMixin, viewsets.ReadOnlyModelViewSet):
    """
    经理收件箱：只看我能管理的员工的 Requests
    """
    queryset = Request.objects.all().select_related("applicant")
    serializer_class = RequestSerializer
    permission_classes = [permissions.IsAuthenticated]
    org_scope_field = "applicant_id"

    filterset_fields = ["status", "applicant_id", "created_at", "category"]
    search_fields = ["title", "payload"]
    ordering_fields = ["created_at", "updated_at", "due_at"]
    ordering = ["-created_at"]


# =========================================================
# Announcements
# =========================================================
class IsAnnouncementPublisher(permissions.BasePermission):
    def has_permission(self, request, view):
        # 读任何人可见；写需要 Admin/Manager 或超管
        if request.method in permissions.SAFE_METHODS:
            return True
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if u.is_superuser:
            return True
        grp_names = getattr(settings, "ANNOUNCEMENT_PUBLISHER_GROUPS", ["Admin", "Manager"])
        return u.groups.filter(name__in=grp_names).exists()


class AnnouncementViewSet(viewsets.ModelViewSet):
    """
    公告列表/详情 + 回执动作（已读、确认、回复） + 统计未读数量 & 一键设为已读
    """
    queryset = Announcement.objects.all().prefetch_related("aud_users", "aud_groups", "aud_tags")
    serializer_class = AnnouncementSerializer
    permission_classes = [IsAnnouncementPublisher]
    pagination_class = SafePageNumberPagination
    ordering = ["-created_at"]

    def get_permissions(self):
        # 列表/详情任何登录用户可见；写入需要发布权限
        if self.action in ["list", "retrieve", "unread_count", "mark_all_read", "read", "acknowledge", "reply"]:
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset().order_by("-created_at")
        u = self.request.user

        # 受众过滤（无受众=全员）
        if u.is_authenticated:
            qs = qs.filter(
                Q(aud_users__isnull=True, aud_groups__isnull=True, aud_tags__isnull=True)
                | Q(aud_users=u)
                | Q(aud_groups__in=u.groups.all())
            ).distinct()
        return qs

    # ---- 回执动作 ----
    def _get_or_create_receipt(self, announcement: Announcement, user: User) -> AnnouncementReceipt:
        rec, _ = AnnouncementReceipt.objects.get_or_create(announcement=announcement, user=user)
        return rec

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        """设置为已读（若不存在回执则创建）"""
        ann = self.get_object()
        rec = self._get_or_create_receipt(ann, request.user)
        if rec.read_at is None:
            rec.read_at = timezone.now()
            rec.save(update_fields=["read_at"])
        return response.Response(AnnouncementReceiptSerializer(rec, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        """确认/签收"""
        ann = self.get_object()
        rec = self._get_or_create_receipt(ann, request.user)
        if rec.acknowledged_at is None:
            # 若未读，顺便标记已读
            if rec.read_at is None:
                rec.read_at = timezone.now()
            rec.acknowledged_at = timezone.now()
            rec.save(update_fields=["read_at", "acknowledged_at"])
        return response.Response(AnnouncementReceiptSerializer(rec, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        """回复文本；同时标记已读/已回复"""
        ann = self.get_object()
        text = (request.data.get("reply_text") or "").strip()
        rec = self._get_or_create_receipt(ann, request.user)
        # 标记已读 + 回复时间
        if rec.read_at is None:
            rec.read_at = timezone.now()
        rec.reply_text = text
        rec.replied_at = timezone.now()
        rec.save(update_fields=["read_at", "reply_text", "replied_at"])
        return response.Response(AnnouncementReceiptSerializer(rec, context={"request": request}).data)

    # ---- 统计/批处理 ----
    @action(detail=False, methods=["get"])
    def unread_count(self, request):
        """当前用户未读公告数量：无回执或 read_at 为空"""
        u = request.user

        # 先筛受众范围内的公告
        anns = self.get_queryset().values_list("id", flat=True)

        # 找到这些公告里用户已有的回执（只取 id / read_at）
        receipts = AnnouncementReceipt.objects.filter(
            user=u, announcement_id__in=anns
        ).values_list("announcement_id", "read_at")

        have = {aid: read_at for aid, read_at in receipts}
        # 未读 = 无回执 或 read_at 为 None
        cnt = 0
        for aid in anns:
            if aid not in have or have[aid] is None:
                cnt += 1
        return response.Response({"unread": cnt})

    @action(detail=False, methods=["post"])
    def mark_all_read(self, request):
        """将受众范围内所有公告标记为已读（批量 upsert 回执）"""
        u = request.user
        now = timezone.now()

        anns = list(self.get_queryset().values_list("id", flat=True))
        if not anns:
            return response.Response({"ok": True, "affected": 0})

        # 先把已存在但未读的回执置 read_at
        affected = AnnouncementReceipt.objects.filter(
            user=u, announcement_id__in=anns, read_at__isnull=True
        ).update(read_at=now)

        # 对没有回执的公告批量创建回执（已读）
        existing_ids = set(
            AnnouncementReceipt.objects.filter(user=u, announcement_id__in=anns)
            .values_list("announcement_id", flat=True)
        )
        to_create = [
            AnnouncementReceipt(user=u, announcement_id=aid, read_at=now)
            for aid in anns
            if aid not in existing_ids
        ]
        if to_create:
            AnnouncementReceipt.objects.bulk_create(to_create, ignore_conflicts=True)
            affected += len(to_create)

        return response.Response({"ok": True, "affected": affected})


# =========================================================
# Surveys（按部门授权扩展 + Team 端点）
# =========================================================
class IsSurveyPublisher(permissions.BasePermission):
    def has_permission(self, request, view):
        # 读任何人可见；写需要 Admin/Manager 或超管
        if request.method in permissions.SAFE_METHODS:
            return True
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if u.is_superuser:
            return True
        grp_names = getattr(
            settings,
            "SURVEY_PUBLISHER_GROUPS",
            getattr(settings, "ANNOUNCEMENT_PUBLISHER_GROUPS", ["Admin", "Manager"]),
        )
        return u.groups.filter(name__in=grp_names).exists()


class SurveyViewSet(viewsets.ModelViewSet):
    """
    问卷发布/填写/查看：
    - 原有功能保持不变（list/detail/create/update/delete/submit/pending_count/my_status/stats）
    - 新增 Team 聚合端点（符合前端 /api/surveys/team/* 调用）：
        1) GET /api/surveys/team/submissions/   （按“我能管理的成员”或本人，返回跨问卷的答卷列表）
        2) GET /api/surveys/team/stats/         （按部门聚合数量与评分）
        3) GET /api/surveys/team/export/        （导出 CSV）
    """
    queryset = Survey.objects.all().prefetch_related("questions__options")
    permission_classes = [IsSurveyPublisher]
    http_method_names = ["get", "post", "put", "patch", "delete"]

    # ====== 工具方法 ======
    def _is_publisher(self, request) -> bool:
        return IsSurveyPublisher().has_permission(request, self)

    def _managed_user_ids(self, request) -> set[int]:
        return set(get_managed_user_ids(request.user))

    def get_serializer_class(self):
        if self.action in ["list"]:
            return SurveyListSerializer
        if self.action in ["create", "update", "partial_update"]:
            return SurveyWriteSerializer
        return SurveyDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        u = self.request.user

        # 仅活跃问卷（普通用户）；发布者可通过 ?include_future=1 查看全部
        include_future = self.request.query_params.get("include_future") == "1"
        if include_future and self._is_publisher(self.request):
            pass
        else:
            now = timezone.now()
            qs = qs.filter(
                Q(start_at__isnull=True) | Q(start_at__lte=now),
                Q(end_at__isnull=True) | Q(end_at__gte=now),
            )

        # 简单受众过滤（无受众=全员可见；否则命中用户/组之一）
        if u.is_authenticated:
            qs = qs.filter(
                Q(aud_users__isnull=True, aud_groups__isnull=True, aud_tags__isnull=True)
                | Q(aud_users=u)
                | Q(aud_groups__in=u.groups.all())
            ).distinct()
        return qs

    # ====== 原有功能：未提交数量 ======
    @action(
        detail=False,
        methods=["get"],
        url_path="pending_count",
        permission_classes=[permissions.IsAuthenticated],
    )
    def pending_count(self, request):
        """
        返回当前用户【可见且在有效期内】的问卷中，仍“未提交”的数量。
        - 可见性/有效期 与 get_queryset() 保持一致
        - “已提交”判定：存在任一 SurveyResponse 记录（去重按 survey_id）
        """
        u = request.user
        visible_ids = list(self.get_queryset().values_list("id", flat=True))
        if not visible_ids:
            return response.Response({"pending": 0})

        submitted_ids = set(
            SurveyResponse.objects.filter(user=u, survey_id__in=visible_ids)
            .values_list("survey_id", flat=True)
        )
        pending = sum(1 for sid in visible_ids if sid not in submitted_ids)
        return response.Response({"pending": pending})

    # ====== 原有功能：提交 ======
    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated])
    def submit(self, request, pk=None):
        survey = self.get_object()
        ser = SurveySubmitSerializer(data=request.data, context={"survey": survey, "request": request})
        ser.is_valid(raise_exception=True)
        data = ser.save()
        return response.Response(data, status=status.HTTP_201_CREATED)

    # ====== 原有功能：总览统计（新增 scope 支持） ======
    @action(detail=True, methods=["get"], permission_classes=[IsSurveyPublisher])
    def stats(self, request, pk=None):
        """
        默认全量统计；若 ?scope=managed 且当前用户是“经理”类型（存在辖内成员），
        则仅统计“我能管理的成员”的答卷。
        发布者（is_staff/superuser 或配置组）也可带 ?scope=managed 来看“我所管理的团队”范围。
        """
        survey = self.get_object()
        scope = (request.query_params.get("scope") or "").lower()

        resp_qs = SurveyResponse.objects.filter(survey=survey)
        if scope == "managed":
            ids = self._managed_user_ids(request)
            if ids:
                resp_qs = resp_qs.filter(user_id__in=ids)
            else:
                # 没有辖内成员 → 返回空统计
                return response.Response({
                    "id": survey.id, "title": survey.title,
                    "total_responses": 0, "questions": []
                })

        out = {
            "id": survey.id,
            "title": survey.title,
            "total_responses": resp_qs.count(),
            "questions": []
        }

        # 为了按范围统计答案，需要先拿到 response_id 集合
        resp_ids = list(resp_qs.values_list("id", flat=True))

        for q in survey.questions.all():
            item = {"id": q.id, "text": q.text, "type": q.type}
            if q.type in [SurveyQuestion.SINGLE, SurveyQuestion.MULTI]:
                counts = (
                    SurveyAnswer.objects
                    .filter(question=q, option__isnull=False, response_id__in=resp_ids)
                    .values("option_id")
                    .annotate(count=Count("id"))
                )
                by_id = {c["option_id"]: c["count"] for c in counts}
                item["options"] = [
                    {"id": o.id, "text": o.text, "count": by_id.get(o.id, 0)}
                    for o in q.options.all()
                ]
            elif q.type == SurveyQuestion.TEXT:
                item["count"] = SurveyAnswer.objects.filter(
                    question=q, response_id__in=resp_ids
                ).exclude(value_text="").count()
            elif q.type == SurveyQuestion.NUMBER:
                agg = SurveyAnswer.objects.filter(
                    question=q, response_id__in=resp_ids
                ).aggregate(
                    count=Count("id"),
                    avg=Avg("value_number"),
                )
                item.update(agg)
            elif q.type == SurveyQuestion.RATING:
                qs_ans = SurveyAnswer.objects.filter(
                    question=q, value_rating__isnull=False, response_id__in=resp_ids
                )
                dist = (
                    qs_ans.annotate(r=Cast("value_rating", IntegerField()))
                          .values("r").annotate(count=Count("id")).order_by("r")
                )
                item["count"] = qs_ans.count()
                item["avg"] = qs_ans.aggregate(avg=Avg("value_rating"))["avg"]
                item["distribution"] = {row["r"]: row["count"] for row in dist}
            out["questions"].append(item)
        return response.Response(out)

    # ====== 原有功能：我的提交状态 ======
    @action(
        detail=True,
        methods=["get"],
        url_path="my_status",
        permission_classes=[permissions.IsAuthenticated],
    )
    def my_status(self, request, pk=None):
        survey = self.get_object()
        qs = SurveyResponse.objects.filter(survey=survey, user=request.user)
        # ✅ 用 submitted_at，而不是 created_at
        last = qs.order_by("-submitted_at", "-id").first()
        return response.Response({
            "submitted": qs.exists(),
            "last_response_id": last.id if last else None,
            "last_submitted_at": getattr(last, "submitted_at", None),
        })

    # ====== 新增：答卷列表（按部门范围） ======
    @action(
        detail=True,
        methods=["get"],
        url_path="responses",
        permission_classes=[permissions.IsAuthenticated],
    )
    def responses_list(self, request, pk=None):
        """
        返回问卷答卷列表：
        - 发布者：查看全量
        - 经理：仅查看“我能管理的成员”的答卷
        - 普通用户：仅查看“自己”的答卷
        支持分页（沿用全局分页器设置）
        """
        survey = self.get_object()
        qs = SurveyResponse.objects.filter(survey=survey).select_related("user").order_by("-submitted_at", "-id")

        if self._is_publisher(request):
            pass  # 全量
        else:
            managed = self._managed_user_ids(request)
            if managed:
                qs = qs.filter(user_id__in=managed)
            else:
                qs = qs.filter(user=request.user)

        page = self.paginate_queryset(qs)
        data_qs = page or qs

        rows = []
        for r in data_qs:
            rows.append({
                "id": r.id,
                "user_id": r.user_id,
                "user_name": getattr(r.user, "get_full_name", lambda: r.user.username)(),
                "submitted_at": getattr(r, "submitted_at", None),
                "answers_count": getattr(r, "answers", []).count() if hasattr(r, "answers") else None,
            })

        if page is not None:
            return self.get_paginated_response(rows)
        return response.Response(rows)

    # ====== 新增：答卷导出 CSV（按部门范围） ======
    @action(
        detail=True,
        methods=["get"],
        url_path="responses/export",
        permission_classes=[permissions.IsAuthenticated],
    )
    def responses_export(self, request, pk=None):
        """
        导出 CSV：
        columns: response_id, user_id, user_name, submitted_at
        范围规则同 responses_list
        """
        survey = self.get_object()
        qs = SurveyResponse.objects.filter(survey=survey).select_related("user").order_by("user_id", "-submitted_at", "-id")

        if self._is_publisher(request):
            pass
        else:
            managed = self._managed_user_ids(request)
            if managed:
                qs = qs.filter(user_id__in=managed)
            else:
                qs = qs.filter(user=request.user)

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["response_id", "user_id", "user_name", "submitted_at"])
        for r in qs:
            w.writerow([
                r.id,
                r.user_id,
                getattr(r.user, "get_full_name", lambda: r.user.username)(),
                getattr(r, "submitted_at", ""),
            ])
        data = buf.getvalue()
        buf.close()

        filename = f"survey_{survey.id}_responses.csv"
        resp = HttpResponse(data, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename=\"{filename}\"'
        return resp

    # ====== 新增：Team 端点（无 survey id）以匹配前端 ======
    @action(detail=False, methods=["get"], url_path="team/submissions", permission_classes=[permissions.IsAuthenticated])
    def team_submissions(self, request):
        """跨问卷的团队答卷列表（受管理范围过滤）"""
        ids = self._managed_user_ids(request)
        qs = SurveyResponse.objects.select_related("user").order_by("-submitted_at", "-id")
        if ids:
            qs = qs.filter(user_id__in=ids)
        else:
            qs = qs.filter(user=request.user)

        rows = []
        for r in qs[:500]:
            rating_avg = SurveyAnswer.objects.filter(response_id=r.id, value_rating__isnull=False).aggregate(avg=Avg("value_rating"))["avg"]
            dept_name = getattr(getattr(r.user, "department", None), "name", "")
            rows.append({
                "id": r.id,
                "user_name": getattr(r.user, "username", ""),
                "department_name": dept_name,
                "submitted_at": getattr(r, "submitted_at", None),
                "score": round(rating_avg or 0, 2) if rating_avg is not None else None,
            })
        return Response(rows)

    @action(detail=False, methods=["get"], url_path="team/stats", permission_classes=[permissions.IsAuthenticated])
    def team_stats(self, request):
        """按部门聚合统计（数量、平均评分）"""
        ids = self._managed_user_ids(request)
        qs = SurveyResponse.objects.select_related("user").all()
        if ids:
            qs = qs.filter(user_id__in=ids)
        else:
            qs = qs.filter(user=request.user)

        data = []
        for r in qs[:2000]:
            rating_avg = SurveyAnswer.objects.filter(response_id=r.id, value_rating__isnull=False).aggregate(avg=Avg("value_rating"))["avg"]
            dept_name = getattr(getattr(r.user, "department", None), "name", "") or "—"
            data.append((dept_name, rating_avg))

        agg = {}
        for dept, s in data:
            rec = agg.setdefault(dept, {"sum": 0.0, "cnt": 0})
            if s is not None:
                rec["sum"] += float(s)
                rec["cnt"] += 1

        rows = []
        for dept, rec in agg.items():
            avg = (rec["sum"] / rec["cnt"]) if rec["cnt"] else None
            rows.append({"department_name": dept, "count": rec["cnt"], "avg_score": round(avg, 2) if avg is not None else None})

        rows.sort(key=lambda x: x["department_name"])
        return Response(rows)

    @action(detail=False, methods=["get"], url_path="team/export", permission_classes=[permissions.IsAuthenticated])
    def team_export(self, request):
        """导出团队答卷 CSV"""
        ids = self._managed_user_ids(request)
        qs = SurveyResponse.objects.select_related("user").order_by("user_id", "-submitted_at", "-id")
        if ids:
            qs = qs.filter(user_id__in=ids)
        else:
            qs = qs.filter(user=request.user)

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "user_name", "department_name", "submitted_at", "score"])
        for r in qs[:5000]:
            rating_avg = SurveyAnswer.objects.filter(response_id=r.id, value_rating__isnull=False).aggregate(avg=Avg("value_rating"))["avg"]
            dept_name = getattr(getattr(r.user, "department", None), "name", "")
            w.writerow([
                r.id,
                getattr(r.user, "username", ""),
                dept_name,
                getattr(r, "submitted_at", ""),
                round(rating_avg or 0, 2) if rating_avg is not None else "",
            ])
        data = buf.getvalue()
        buf.close()

        resp = HttpResponse(data, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="survey_team_export.csv"'
        return resp

# --- Org 权限：管理员/经理才可写 ---
class IsOrgManagerOrAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return request.user and request.user.is_authenticated
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if getattr(u, "is_superuser", False) or getattr(u, "is_staff", False):
            return True
        # 兼容你们项目里的“经理”定义
        return getattr(getattr(u, "permissions", None), "is_manager", False) or u.groups.filter(name__in=["Admin","Manager"]).exists()

from django.views.decorators.http import require_GET
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

User = get_user_model()

@login_required
@require_GET
def search_users(request):
    # 兼容 ?q= 或 ?query=
    q = (request.GET.get("q") or request.GET.get("query") or "").strip()
    if not q:
        return JsonResponse([], safe=False)

    qs = User.objects.filter(
        Q(username__icontains=q) |
        Q(first_name__icontains=q) |
        Q(last_name__icontains=q)
    ).order_by("username")[:20]

    data = []
    for u in qs:
        avatar = getattr(u, "avatar_url", None) or getattr(u, "avatar", None)
        if avatar and hasattr(avatar, "url"):  # 如果是 ImageField/FileField
            avatar = avatar.url
        data.append({
            "id": u.id,
            "username": u.username,
            "full_name": f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip(),
            "avatar_url": avatar or "",
        })

    return JsonResponse(data, safe=False)

from rest_framework import viewsets, permissions, filters
from .serializers_profiles import (
    EmployeeStaticProfileSerializer, EmployeeDynamicSnapshotSerializer
)
from .models_profile import EmployeeStaticProfile
from .models_timeseries import EmployeeDynamicSnapshot

class EmployeeStaticProfileViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = EmployeeStaticProfile.objects.select_related("user").all()
    serializer_class = EmployeeStaticProfileSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [filters.OrderingFilter, filters.SearchFilter]
    search_fields = ["user__username", "department"]
    ordering = ["-updated_at"]

class EmployeeDynamicSnapshotViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = EmployeeDynamicSnapshot.objects.select_related("user").all()
    serializer_class = EmployeeDynamicSnapshotSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [filters.OrderingFilter, filters.SearchFilter]
    search_fields = ["user__username"]
    ordering = ["-end_at", "-id"]
