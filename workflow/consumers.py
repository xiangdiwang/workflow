# -*- coding: utf-8 -*-
from __future__ import annotations
import logging, re
from typing import Any, Dict, List, Optional
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

logger = logging.getLogger(__name__)
_PRESENCE: Dict[str, set] = {}

try:
    from .models_chat import ChatThread, ChatMessage, ChatMembership
except Exception:
    ChatThread = ChatMessage = ChatMembership = None  # type: ignore


def _safe_group_name(slug: Optional[str]) -> Optional[str]:
    if not slug: return None
    s = re.sub(r"[^a-z0-9_-]+", "-", slug.lower()).strip("-")
    if not s: return None
    return f"chat-{s}"[:100]


class TeamRoomConsumer(AsyncJsonWebsocketConsumer):
    group: Optional[str] = None
    team_id: Optional[str] = None
    user_id: Optional[int] = None
    username: Optional[str] = None

    async def connect(self):
        try:
            kwargs = (self.scope.get("url_route") or {}).get("kwargs") or {}
            self.team_id = str(kwargs.get("team_id") or "").strip()
            self.group = _safe_group_name(f"team-{self.team_id}") if self.team_id else None
            user = self.scope.get("user") or AnonymousUser()
            self.username = getattr(user, "username", "anonymous")
            self.user_id = getattr(user, "id", None)
            if not self.team_id: await self.close(code=4400); return
            if not getattr(user, "is_authenticated", False): await self.close(code=4401); return
            await self.accept()
            if self.group:
                try: await self.channel_layer.group_add(self.group, self.channel_name)
                except Exception: logger.exception("team group_add failed")
            await self.send_json({"type": "status", "ok": True, "team": self.team_id})
            if self.group and self.user_id is not None:
                _PRESENCE.setdefault(self.group, set()).add(self.user_id)
                await self._broadcast_presence()
        except Exception:
            logger.exception("TeamRoomConsumer.connect failed")
            try: await self.send_json({"type": "error", "code": 4500})
            finally: await self.close(code=4500)

    async def disconnect(self, code):
        try:
            if self.group:
                try: await self.channel_layer.group_discard(self.group, self.channel_name)
                except Exception: logger.exception("team group_discard failed")
            if self.group and self.user_id is not None and self.group in _PRESENCE:
                _PRESENCE[self.group].discard(self.user_id)
                if not _PRESENCE[self.group]: _PRESENCE.pop(self.group, None)
                await self._broadcast_presence()
        except Exception: logger.exception("TeamRoomConsumer.disconnect error")

    async def receive_json(self, content: Dict[str, Any], **kwargs):
        try:
            if (content.get("type") or "").lower() == "ping":
                await self.send_json({"type": "pong", "ts": content.get("ts")}); return
            await self.send_json({"type": "echo", "data": content})
        except Exception: logger.exception("TeamRoomConsumer.receive_json error")

    async def _broadcast_presence(self):
        try:
            if not self.group: return
            cnt = len(_PRESENCE.get(self.group, set()))
            await self.channel_layer.group_send(self.group, {"type": "team.presence", "payload": {"team": self.team_id, "count": cnt}})
        except Exception: logger.exception("team presence broadcast failed")
    async def team_presence(self, event: Dict[str, Any]): await self.send_json({"type": "presence", **(event.get("payload") or {})})


class ChatRoomConsumer(AsyncJsonWebsocketConsumer):
    slug: Optional[str] = None
    group: Optional[str] = None
    user_id: Optional[int] = None
    username: Optional[str] = None
    thread: Any = None  # ChatThread

    async def _safe_send(self, payload: dict):
        try:
            await self.send_json(payload)
        except Exception:
            logger.exception("chat safe_send failed")

    async def connect(self):
        try:
            # 1) 解析路由 & 用户
            kwargs = (self.scope.get("url_route") or {}).get("kwargs") or {}
            self.slug = (kwargs.get("room") or "").strip()           # 只取 room（ws_routes）
            user = getattr(self.scope, "user", None) or AnonymousUser()
            self.username = getattr(user, "username", "anonymous")
            self.user_id = getattr(user, "id", None)
            self.group = _safe_group_name(self.slug)

            logger.info(
                "chat.connect try slug=%s group=%s user=%s auth=%s",
                self.slug, self.group, self.username, getattr(user, "is_authenticated", False)
            )

            # 2) 基本校验
            if not self.slug:
                await self._safe_send({"type": "error", "code": 4400, "reason": "bad_slug"})
                await self.close(code=4400)
                return

            if not getattr(user, "is_authenticated", False):
                await self._safe_send({"type": "error", "code": 4401, "reason": "unauthenticated"})
                await self.close(code=4401)
                return

            # 3) 线程 & 成员校验
            self.thread = await self._get_thread(self.slug)
            if self.thread is None:
                await self._safe_send({"type": "error", "code": 4404, "reason": "thread_not_found"})
                await self.close(code=4404)
                return

            ok = await self._ensure_membership(self.thread.id, self.user_id)
            if not ok:
                await self._safe_send({"type": "error", "code": 4403, "reason": "forbidden"})
                await self.close(code=4403)
                return

            # 4) 先接受连接，让前端从 Offline 变为 Online
            await self.accept()
            await self._safe_send({"type": "chat.hello", "slug": self.slug, "username": self.username})

            # 5) 尝试加入组（即便失败也不强制断开，避免“连上就被杀”）
            try:
                if not self.group:
                    raise ValueError("empty group")
                if self.channel_layer is None:
                    raise RuntimeError("channel_layer is None")
                await self.channel_layer.group_add(self.group, self.channel_name)
            except Exception:
                logger.exception("chat group_add failed slug=%s group=%s", self.slug, self.group)
                await self._safe_send({"type": "warn", "code": 4501, "reason": "group_add_failed"})

            # 6) 下发最近历史
            try:
                items = await self._get_history(self.thread.id, 50)
                await self._safe_send({"type": "chat.history", "items": items})
            except Exception:
                logger.exception("chat history load failed slug=%s", self.slug)
                await self._safe_send({"type": "warn", "code": 4502, "reason": "load_history_failed"})

            # 7) presence（不因失败中断）
            try:
                if self.group and self.user_id:
                    _PRESENCE.setdefault(self.group, set()).add(self.user_id)
                    await self._broadcast_presence()
            except Exception:
                logger.exception("chat presence broadcast failed slug=%s", self.slug)

            logger.info("chat.connect ok slug=%s user=%s", self.slug, self.username)

        except Exception:
            logger.exception("ChatRoomConsumer.connect failed")
            try:
                await self._safe_send({"type": "error", "code": 4500, "reason": "connect_failed"})
            finally:
                await self.close(code=4500)

    async def disconnect(self, code):
        try:
            if self.group and self.user_id:
                try:
                    # 清 presence
                    st = _PRESENCE.get(self.group)
                    if isinstance(st, set) and self.user_id in st:
                        st.discard(self.user_id)
                    await self._broadcast_presence()
                except Exception:
                    logger.exception("chat presence cleanup failed slug=%s", self.slug)

                # 退组
                try:
                    if self.channel_layer is not None:
                        await self.channel_layer.group_discard(self.group, self.channel_name)
                except Exception:
                    logger.exception("chat group_discard failed slug=%s group=%s", self.slug, self.group)
        finally:
            await super().disconnect(code)


    async def receive_json(self, content: Dict[str, Any], **kwargs):
        try:
            t = (content.get("type") or "").lower()
            if t == "ping":
                await self.send_json({"type": "pong", "ts": content.get("ts")}); return
            if t in ("typing", "chat.typing"):
                if self.group:
                    await self.channel_layer.group_send(self.group, {"type": "typing", "payload": {"user": self.username}})
                return
            if t in ("chat.message", "chat.send"):
                text = (content.get("text") or content.get("message") or content.get("payload", {}).get("text") or "").strip()
                if not text or not self.thread or self.user_id is None: return
                msg = await self._save_message(self.thread.id, self.user_id, text)
                payload = {"id": msg["id"], "user": self.username, "text": text, "ts": msg["ts"]}
                if self.group: await self.channel_layer.group_send(self.group, {"type": "chat.message", "payload": payload})
                else:         await self.send_json({"type": "chat.message", **payload})
        except Exception: logger.exception("ChatRoomConsumer.receive_json error")

    async def chat_message(self, event: Dict[str, Any]): await self.send_json({"type": "chat.message", **(event.get("payload") or {})})
    async def typing(self, event: Dict[str, Any]):        await self.send_json({"type": "typing", **(event.get("payload") or {})})

    async def _broadcast_presence(self):
        try:
            if not self.group: return
            online = list(_PRESENCE.get(self.group, set()))
            await self.channel_layer.group_send(self.group, {"type": "presence.state", "payload": {"online": online, "count": len(online)}})
        except Exception: logger.exception("chat presence broadcast failed")

    # ---- DB ----
    @database_sync_to_async
    def _get_thread(self, slug: str):
        if ChatThread is None: return None
        try:    return ChatThread.objects.get(slug=slug)
        except ChatThread.DoesNotExist: return None

    @database_sync_to_async
    def _ensure_membership(self, thread_id: int, user_id: Optional[int]) -> bool:
        if ChatThread is None or user_id is None: return False
        th = ChatThread.objects.get(id=thread_id)
        if th.kind in ("public", "dept"):
            try: th.participants.add(user_id)
            except Exception:
                try: ChatMembership.objects.get_or_create(thread=th, user_id=user_id)
                except Exception: pass
            return True
        try:    return th.participants.filter(id=user_id).exists()
        except Exception:
            return ChatMembership.objects.filter(thread=th, user_id=user_id).exists()

    @database_sync_to_async
    def _get_history(self, thread_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        if ChatMessage is None: return []
        qs = (ChatMessage.objects.filter(thread_id=thread_id)
              .order_by("-id")
              .values("id", "sender__username", "content", "created_at")[:limit])
        rows = list(qs)[::-1]
        return [{"id": r["id"], "user": r["sender__username"] or "unknown",
                 "text": r["content"], "ts": r["created_at"].isoformat()} for r in rows]

    @database_sync_to_async
    def _save_message(self, thread_id: int, user_id: int, text: str) -> Dict[str, Any]:
        if ChatMessage is None: return {}
        msg = ChatMessage.objects.create(thread_id=thread_id, sender_id=user_id, content=text)
        ChatThread.objects.filter(id=thread_id).update(last_message_at=timezone.now())
        return {"id": msg.id, "ts": msg.created_at.isoformat()}













