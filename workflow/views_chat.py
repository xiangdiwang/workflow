# views_chat.py
# -*- coding: utf-8 -*-
from typing import Iterable, List, Dict, Any
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404

from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models_chat import ChatThread, ChatMessage, ChatMembership

User = get_user_model()

# ---------------- helpers ----------------
def _abs(request, url: str) -> str:
    if not url:
        return ""
    try:
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return request.build_absolute_uri(url)
    except Exception:
        return url

def user_lite(u: User, request) -> Dict[str, Any]:
    if not u:
        return {}
    avatar = getattr(u, "avatar_url", None) or getattr(u, "avatar", None)
    if hasattr(avatar, "url"):
        avatar = avatar.url
    return {
        "id": u.id,
        "username": getattr(u, "username", "") or "",
        "first_name": getattr(u, "first_name", "") or "",
        "last_name": getattr(u, "last_name", "") or "",
        "avatar_url": _abs(request, avatar or ""),
    }

class IsParticipant(permissions.BasePermission):
    def has_object_permission(self, request, view, obj: ChatThread):
        u = request.user
        try:
            return obj.participants.filter(id=u.id).exists()
        except Exception:
            return ChatMembership.objects.filter(thread=obj, user=u).exists()

def _threads_for_user(u: User):
    qs = ChatThread.objects.all()
    try:
        return qs.filter(participants=u).distinct()
    except Exception:
        # 兼容不同的关联字段命名
        for rel in ("memberships__user", "chatmembership__user", "participants__id"):
            try:
                return qs.filter(**{rel: u if "__id" not in rel else u.id}).distinct()
            except Exception:
                continue
    return qs.none()

# ---------------- Thread APIs ----------------
class ThreadViewSet(viewsets.ModelViewSet):
    queryset = ChatThread.objects.all()
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes: tuple = ()
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return _threads_for_user(self.request.user).order_by("-last_message_at", "-created_at")

    def list(self, request, *args, **kwargs):
        qs = self.get_queryset().prefetch_related("participants", "messages")
        me = request.user
        data: List[Dict[str, Any]] = []
        for th in qs:
            last_msg = th.messages.order_by("-id").first()
            data.append({
                "id": th.id,
                "kind": th.kind,
                "slug": getattr(th, "slug", "") or "",
                "title": getattr(th, "title", "") or "",
                "participants": [user_lite(u, request) for u in th.participants.all()],
                "last_message_at": getattr(last_msg, "created_at", None),
                "unread": getattr(getattr(th, "memberships", None).filter(user=me).first(), "unread", 0)
                          if hasattr(th, "memberships") else 0,
            })
        return Response(data)

    # 允许 POST /chat/threads/?kind=group 走 create_group
    def create(self, request, *args, **kwargs):
        if (request.data.get("kind") or "").lower() == "group":
            return self.create_group(request)
        return super().create(request, *args, **kwargs)

    @action(detail=False, methods=["post"], url_path="ensure_dm")
    def ensure_dm(self, request):
        """确保与 target_user 存在一个 DM：
        - 若已存在（即便我曾退出），复用并把我加入；
        - 若不存在则创建。
        """
        # 目标用户
        try:
            target_id = int(request.data.get("target_user_id") or request.data.get("user_id") or 0)
        except (TypeError, ValueError):
            target_id = 0
        if not target_id:
            return Response({"detail": "target_user_id required"}, status=400)

        me = request.user
        try:
            other = User.objects.get(pk=target_id)
        except User.DoesNotExist:
            return Response({"detail": "user not found"}, status=404)

        # 稳定 slug（基于 id，避免重复）
        a, b = sorted([me.id, other.id])
        slug = f"dm-{a}-{b}"

        # 注意：用全表查，不走 self.get_queryset()（否则“我已退出”的旧线程查不到）
        th = ChatThread.objects.filter(kind="dm", slug=slug).first()
        if not th:
            th = ChatThread.objects.create(kind="dm", slug=slug, title="")

        # 确保双方都在 participants 里
        try:
            if not th.participants.filter(id=me.id).exists():
                th.participants.add(me)
            if not th.participants.filter(id=other.id).exists():
                th.participants.add(other)
        except Exception:
            # 如果你的模型不用 M2M，用 Membership 表
            ChatMembership.objects.get_or_create(thread=th, user=me)
            ChatMembership.objects.get_or_create(thread=th, user=other)

        last_msg = getattr(th, "messages", None).order_by("-id").first() if hasattr(th, "messages") else None
        data = {
            "id": th.id,
            "kind": th.kind,
            "slug": th.slug or "",
            "title": th.title or "",
            "participants": [user_lite(u, request) for u in th.participants.all()],
            "last_message_at": getattr(last_msg, "created_at", None) if last_msg else None,
            "unread": 0,
        }
        return Response(data, status=status.HTTP_200_OK)

    @action(methods=["POST"], detail=False, url_path="create_group")
    def create_group(self, request):
        title = (request.data.get("title") or "").strip() or ""
        user_ids = request.data.get("user_ids") or request.data.get("participants") or []
        if not isinstance(user_ids, Iterable):
            return Response({"detail": "user_ids must be list"}, status=400)

        users = list(User.objects.filter(id__in=user_ids).distinct())
        if request.user not in users:
            users.append(request.user)

        base = (title or f"group-{timezone.now().strftime('%Y%m%d%H%M%S')}").lower().replace(" ", "-")
        slug = f"grp-{base}"

        with transaction.atomic():
            th = ChatThread.objects.create(kind="group", title=title, slug=slug, created_by=request.user)
            try:
                th.participants.add(*users)
            except Exception:
                for u in users:
                    ChatMembership.objects.get_or_create(thread=th, user=u)

        data = {
            "id": th.id,
            "kind": th.kind,
            "slug": th.slug or "",
            "title": th.title or "",
            "participants": [user_lite(u, request) for u in th.participants.all()],
            "last_message_at": None,
            "unread": 0,
        }
        return Response(data, status=201)

    @action(methods=["POST"], detail=True, url_path="read")
    def mark_read(self, request, pk=None):
        th = get_object_or_404(ChatThread, id=pk)
        self.check_object_permissions(request, th)
        last = ChatMessage.objects.filter(thread=th).order_by("-id").first()
        last_id = last.id if last else None
        ChatMembership.objects.update_or_create(
            thread=th, user=request.user, defaults={"last_read_id": last_id}
        )
        return Response({"ok": True, "last_read_id": last_id})

    def destroy(self, request, pk=None):
        """
        DELETE /api/chat/threads/<id>/
        默认：只把“我”从会话里移除（对我删除/退出群）。
        ?for_all=1 且当前用户为创建者/管理员/超级用户时：删除整个会话（对所有人）。
        """
        th = get_object_or_404(ChatThread, id=pk)
        self.check_object_permissions(request, th)
        u = request.user

        for_all = str(request.query_params.get("for_all") or request.data.get("for_all") or "").lower() in ("1", "true", "yes", "y")
        if for_all:
            is_admin = (
                getattr(u, "is_superuser", False)
                or getattr(th, "created_by_id", None) == u.id
                or ChatMembership.objects.filter(thread=th, user=u, role__in=["owner", "admin"]).exists()
            )
            if not is_admin:
                return Response({"detail": "for_all requires owner/admin"}, status=status.HTTP_403_FORBIDDEN)
            th.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        # 仅对发起者删除：移除参与关系
        try:
            th.participants.remove(u)
        except Exception:
            ChatMembership.objects.filter(thread=th, user=u).delete()

        # 如果没有任何成员了，清理掉会话
        try:
            remaining = th.participants.count()
        except Exception:
            remaining = ChatMembership.objects.filter(thread=th).count()
        if remaining == 0:
            th.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)

# ---------------- Message APIs ----------------
class MessageViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated, IsParticipant]
    throttle_classes: tuple = ()

    def _thread(self) -> ChatThread:
        thread_id = int(self.kwargs.get("thread_id"))
        th = get_object_or_404(ChatThread, id=thread_id)
        self.check_object_permissions(self.request, th)
        return th

    def _message_dict(self, m: ChatMessage, request) -> Dict[str, Any]:
        return {
            "id": m.id,
            "content": m.content,
            "attachments": getattr(m, "attachments", []) or [],
            "sender": user_lite(m.sender, request) if m.sender_id else None,
            "created_at": getattr(m, "created_at", None),
            "edited_at": getattr(m, "edited_at", None),
            "recalled_at": getattr(m, "recalled_at", None),
            "meta": getattr(m, "meta", {}) or {},
        }

    # GET /threads/<id>/messages/?limit=&before=
    def list(self, request, thread_id: int):
        th = self._thread()
        try:
            limit = int(request.query_params.get("limit", 50))
        except Exception:
            limit = 50
        try:
            before = int(request.query_params.get("before"))
        except Exception:
            before = None

        qs = ChatMessage.objects.filter(thread=th).select_related("sender").order_by("-id")
        if before:
            qs = qs.filter(id__lt=before)
        rows = list(qs[: min(200, max(1, limit))])
        rows.reverse()
        data = [self._message_dict(m, request) for m in rows]
        return Response({"results": data})

    # POST /threads/<id>/messages/
    def create(self, request, thread_id: int):
        th = self._thread()
        text = (request.data.get("content") or "").strip()
        if not text:
            return Response({"detail": "empty"}, status=400)

        msg = ChatMessage.objects.create(thread=th, sender=request.user, content=text)
        th.last_message_at = timezone.now()
        th.save(update_fields=["last_message_at"])

        ChatMembership.objects.update_or_create(
            thread=th, user=request.user, defaults={"last_read_id": msg.id}
        )

        return Response(self._message_dict(msg, request), status=201)

    # DELETE /threads/<id>/messages/<pk>/
    def destroy(self, request, thread_id: int, pk: int = None):
        th = self._thread()
        msg = get_object_or_404(ChatMessage, id=pk, thread=th)
        u = request.user
        is_admin = (
            getattr(u, "is_superuser", False)
            or ChatMembership.objects.filter(thread=th, user=u, role__in=["owner", "admin"]).exists()
        )
        if msg.sender_id != u.id and not is_admin:
            return Response({"detail": "forbidden"}, status=403)

        if not msg.recalled_at:
            msg.recalled_at = timezone.now()
            msg.content = ""
            msg.save(update_fields=["recalled_at", "content"])
        return Response(status=204)




