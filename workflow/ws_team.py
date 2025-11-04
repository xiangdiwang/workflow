# workflow/ws_team.py
from __future__ import annotations

import logging
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.contrib.auth.models import AnonymousUser

log = logging.getLogger(__name__)

# 如需强制校验“必须是该团队成员”，把这个改为 True
ENFORCE_TEAM_MEMBERSHIP = False


class TeamConsumer(AsyncJsonWebsocketConsumer):
    """
    WebSocket endpoint: /ws/team/<team_id>/

    兼容两种组名：
      - team-<id>
      - team.<id>

    兼容两套事件名（生产者可能不同写法）：
      - type='progress.update' / 'meeting.event'
      - type='team.progress'   / 'team.meeting'

    统一下发事件：
      - {"type":"team.progress", ...}
      - {"type":"team.meeting_created|updated|ended", ...}
      - {"type":"team.hello", "team_id": <int>}
    """

    async def connect(self):
        try:
            team_id = (self.scope.get("url_route") or {}).get("kwargs", {}).get("team_id")
            if not team_id:
                await self.close(code=4400)
                return

            user = self.scope.get("user") or AnonymousUser()
            if not getattr(user, "is_authenticated", False):
                await self.close(code=4401)
                return

            if ENFORCE_TEAM_MEMBERSHIP:
                # 可选的成员校验（失败时不让进房）
                try:
                    from asgiref.sync import sync_to_async
                    from workflow.models_collab import TeamMember
                    is_member = await sync_to_async(
                        TeamMember.objects.filter(team_id=int(team_id), user_id=getattr(user, "id", None)).exists
                    )()
                    if not is_member:
                        await self.close(code=4403)
                        return
                except Exception as e:
                    log.warning("TeamConsumer: membership check failed/ignored: %s", e)

            self.team_id = str(team_id)
            # 同时加入两种组名，容错不同 producer
            self.groups = {f"team-{self.team_id}", f"team.{self.team_id}"}
            for g in self.groups:
                await self.channel_layer.group_add(g, self.channel_name)

            await self.accept()
            # 握手包，便于前端确认连通
            await self.send_json({"type": "team.hello", "team_id": int(self.team_id)})
        except Exception:
            log.exception("TeamConsumer.connect failed")
            await self.close(code=4500)

    async def disconnect(self, code):
        for g in getattr(self, "groups", []):
            try:
                await self.channel_layer.group_discard(g, self.channel_name)
            except Exception:
                pass

    # ---------- 收到前端消息（支持 ping → pong） ----------
    async def receive_json(self, content, **kwargs):
        try:
            if isinstance(content, dict) and content.get("type") == "ping":
                from datetime import datetime, timezone
                await self.send_json({"type": "pong", "now": datetime.now(timezone.utc).isoformat()})
        except Exception:
            log.exception("TeamConsumer.receive_json error")

    # ---------- dot 命名空间 ----------
    async def progress_update(self, event):
        await self._emit_progress(event)

    async def meeting_event(self, event):
        await self._emit_meeting(event)

    # ---------- team.* 命名空间（兼容别名） ----------
    async def team_progress(self, event):
        await self._emit_progress(event)

    async def team_meeting(self, event):
        await self._emit_meeting(event)

    # ---------- 统一下发 ----------
    async def _emit_progress(self, event):
        payload = (event or {}).get("payload") or {}
        await self.send_json({"type": "team.progress", **payload})

    async def _emit_meeting(self, event):
        p = (event or {}).get("payload") or {}
        action = str(p.get("action") or "updated").lower()
        evt = {
            "created": "team.meeting_created",
            "updated": "team.meeting_updated",
            "ended": "team.meeting_ended",
            "finished": "team.meeting_ended",
            "stopped": "team.meeting_ended",
        }.get(action, "team.meeting_updated")
        await self.send_json({"type": evt, **p})









