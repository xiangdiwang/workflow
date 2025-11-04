import json
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async
from django.contrib.auth.models import AnonymousUser
from ..models_collab import TeamMember, Team
from .. import org_adapter

class TeamConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        try:
            # 1) 基本解析
            self.team_id = int(self.scope["url_route"]["kwargs"]["team_id"])
            user = self.scope.get("user") or AnonymousUser()

            # 2) 未登录：直接拒绝，不抛异常（避免 500）
            if not getattr(user, "is_authenticated", False):
                await self.close(code=4401)  # Unauthorized
                return

            # 3) 成员校验（TeamMember / Org）
            ok_tm = await sync_to_async(
                TeamMember.objects.filter(team_id=self.team_id, user=user).exists
            )()
            ok_org = False
            try:
                team = await sync_to_async(
                    Team.objects.only("source", "source_ref").get
                )(id=self.team_id)
                if team.source == "org" and team.source_ref:
                    ok_org = await sync_to_async(org_adapter.is_org_member)(
                        user.id, team.source_ref, True
                    )
            except Team.DoesNotExist:
                ok_org = False
            except Exception:
                # 任何组织适配器异常都不要让它炸掉连接
                ok_org = False

            if not (ok_tm or ok_org):
                await self.close(code=4403)  # Forbidden
                return

            # 4) 进入组前，确保 channel_layer 可用（避免 None.raise AttributeError → 500）
            if not self.channel_layer:
                await self.close(code=4500)  # 自定义：后端未正确配置 channel layer
                return

            self.group_name = f"team_{self.team_id}"
            await self.channel_layer.group_add(self.group_name, self.channel_name)
            await self.accept()

        except Exception:
            # 兜底：任何意外都不要让握手以 500 告终
            try:
                await self.close(code=4501)  # 自定义：unknown error in connect
            finally:
                # 可选：打印日志到控制台/监控
                import traceback
                traceback.print_exc()

    async def disconnect(self, close_code):
        try:
            if getattr(self, "group_name", None) and self.channel_layer:
                await self.channel_layer.group_discard(self.group_name, self.channel_name)
        except Exception:
            pass

    async def receive(self, text_data=None, bytes_data=None):
        # 如需客户端发消息，可在此校验并 group_send
        return

    # 统一的服务端广播入口：
    # group_send 时请用：{"type": "team.event", "payload": {"type": "...", ...}}
    async def team_event(self, event):
        # 保留 payload 原样（含 type 字段），便于前端判别
        payload = event.get("payload") or {}
        await self.send(text_data=json.dumps(payload))
