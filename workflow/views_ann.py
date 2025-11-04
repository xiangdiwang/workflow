from django.utils import timezone
from django.db.models import Q
from rest_framework import viewsets, permissions, decorators
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.contrib.auth import get_user_model

from .permissions import IsAnnouncementPublisherOrReadOnly
from .models import Announcement, AnnouncementReceipt, Notification
from .serializers import (
    AnnouncementSerializer,
    AnnouncementReceiptSerializer,
    NotificationSerializer,
)
from .services.notify import fanout_announcement

User = get_user_model()


class IsAdminOrReadOnly(permissions.BasePermission):
    def has_permission(self, req, view):
        if req.method in permissions.SAFE_METHODS:
            return req.user and req.user.is_authenticated
        return req.user and req.user.is_authenticated and (
            req.user.is_staff or req.user.is_superuser
        )


def _visible_to(qs, user):
    # 无受众限制 => 全员可见；或命中用户/组/标签
    return (
        qs.filter(
            Q(aud_groups__in=user.groups.all())
            | Q(aud_users=user)
            | Q(
                aud_groups__isnull=True,
                aud_users__isnull=True,
                aud_tags__isnull=True,
            )
        )
        .distinct()
    )


class AnnouncementViewSet(viewsets.ModelViewSet):
    queryset = (
        Announcement.objects.all()
        .select_related("created_by")
        .prefetch_related("aud_groups", "aud_users", "aud_tags")
        .order_by("-pinned", "-created_at")
    )
    serializer_class = AnnouncementSerializer
    permission_classes = [IsAnnouncementPublisherOrReadOnly]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.is_staff or self.request.user.is_superuser:
            return qs
        now = timezone.now()
        return _visible_to(qs, self.request.user).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        )

    def perform_create(self, serializer):
        ann = serializer.save(created_by=self.request.user)
        fanout_announcement(ann)

    @decorators.action(detail=False, methods=["GET"], url_path="unread_count",
                       permission_classes=[permissions.IsAuthenticated])
    def unread_count(self, request):
        """
        返回当前用户【可见且未过期】公告中的未读数量。
        - “未读”定义：无回执记录，或回执 read_at 为空
        - 可见性与有效期，复用本 ViewSet 的 get_queryset() 规则
        """
        user = request.user
        visible_ids = list(self.get_queryset().values_list("id", flat=True))
        if not visible_ids:
            return Response({"count": 0})

        # 用户已有回执（可能已读/未读）
        recs = AnnouncementReceipt.objects.filter(
            user=user, announcement_id__in=visible_ids
        ).values_list("announcement_id", "read_at")

        have = {aid: read_at for aid, read_at in recs}
        # 未读：没有回执 或 read_at 为空
        cnt = sum(1 for aid in visible_ids if (aid not in have) or (have[aid] is None))
        return Response({"count": cnt})

    @decorators.action(detail=True, methods=["POST"])
    def mark_read(self, request, pk=None):
        ann = self.get_object()
        rec, _ = AnnouncementReceipt.objects.get_or_create(
            announcement=ann, user=request.user
        )
        if not rec.read_at:
            rec.read_at = timezone.now()
            rec.save(update_fields=["read_at"])
        return Response({"ok": True})

    @decorators.action(detail=True, methods=["POST"])
    def acknowledge(self, request, pk=None):
        ann = self.get_object()
        # 若你的模型没有 require_receipt 字段，可去掉下面两行
        if hasattr(ann, "require_receipt") and not ann.require_receipt:
            raise ValidationError("This announcement does not require receipt.")
        rec, _ = AnnouncementReceipt.objects.get_or_create(
            announcement=ann, user=request.user
        )
        now = timezone.now()
        if not rec.read_at:
            rec.read_at = now  # ★ 同步标记已读
        rec.acknowledged_at = now
        rec.save(update_fields=["read_at", "acknowledged_at"])
        return Response({"ok": True})

    @decorators.action(detail=True, methods=["POST"])
    def reply(self, request, pk=None):
        ann = self.get_object()
        # 若你的模型没有 require_reply 字段，可去掉下面两行
        if hasattr(ann, "require_reply") and not ann.require_reply:
            raise ValidationError("This announcement does not require reply.")
        text = (request.data.get("text") or "").strip()
        if not text:
            raise ValidationError("Empty reply")
        rec, _ = AnnouncementReceipt.objects.get_or_create(
            announcement=ann, user=request.user
        )
        now = timezone.now()
        if not rec.read_at:
            rec.read_at = now  # ★ 同步标记已读
        rec.reply_text = text
        rec.replied_at = now
        rec.save(update_fields=["read_at", "reply_text", "replied_at"])
        return Response({"ok": True})


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = Notification.objects.filter(user=self.request.user)
        unread = self.request.query_params.get("unread")
        if unread in ("1", "true", "True"):
            qs = qs.filter(read_at__isnull=True)
        return qs.order_by("-created_at")

    @decorators.action(detail=True, methods=["POST"])
    def mark_read(self, request, pk=None):
        n = self.get_object()
        if not n.read_at:
            n.read_at = timezone.now()
            n.save(update_fields=["read_at"])
        return Response({"ok": True})

    @decorators.action(detail=False, methods=["POST"])
    def mark_all_read(self, request):
        Notification.objects.filter(
            user=request.user, read_at__isnull=True
        ).update(read_at=timezone.now())
        return Response({"ok": True})

