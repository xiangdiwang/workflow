import json
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async
from django.utils import timezone
from django.contrib.auth import get_user_model
from .models_chat import ChatThread, ChatMessage, ChatAudit

User = get_user_model()

@database_sync_to_async
def _ensure_dm(me_id:int, target_id:int):
    qs = ChatThread.objects.filter(kind="dm", participants=me_id).filter(participants=target_id)
    if qs.exists():
        return qs.first()
    th = ChatThread.objects.create(kind="dm", created_by_id=me_id)
    th.participants.add(me_id, target_id)
    return th

@database_sync_to_async
def _create_message(thread_id:int, sender_id:int, content:str):
    msg = ChatMessage.objects.create(thread_id=thread_id, sender_id=sender_id, content=content)
    ChatThread.objects.filter(id=thread_id).update(last_message_at=timezone.now())
    ChatAudit.objects.create(message=msg, actor_id=sender_id, action="send", meta={})
    return msg

@database_sync_to_async
def _edit_message(msg_id:int, editor_id:int, content:str):
    msg = ChatMessage.objects.select_related("sender").get(id=msg_id)
    if msg.sender_id != editor_id:
        raise PermissionError("Only sender can edit")
    msg.content = content
    msg.edited_at = timezone.now()
    msg.save(update_fields=["content","edited_at"])
    ChatAudit.objects.create(message=msg, actor_id=editor_id, action="edit", meta={})
    return msg

@database_sync_to_async
def _recall_message(msg_id:int, actor_id:int):
    msg = ChatMessage.objects.select_related("sender").get(id=msg_id)
    if msg.sender_id != actor_id:
        raise PermissionError("Only sender can recall")
    msg.recalled_at = timezone.now()
    msg.save(update_fields=["recalled_at"])
    ChatAudit.objects.create(message=msg, actor_id=actor_id, action="recall", meta={})
    return msg

class ChatConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return
        self.user = user
        await self.accept()

    async def receive_json(self, content, **kwargs):
        t = content.get("type")
        if t == "join_dm":
            target_id = int(content["target_user_id"])
            th = await _ensure_dm(self.user.id, target_id)
            self.room = f"thread_{th.id}"
            await self.channel_layer.group_add(self.room, self.channel_name)
            await self.send_json({"type": "joined", "thread_id": th.id})
        elif t == "send":
            thread_id = int(content["thread_id"])
            body = (content.get("content") or "").strip()
            if not body:
                return
            msg = await _create_message(thread_id, self.user.id, body)
            payload = {
                "type":"chat.message",
                "event":"send",
                "data":{
                    "id": msg.id,
                    "thread_id": thread_id,
                    "sender_id": self.user.id,
                    "content": msg.content,
                    "created_at": msg.created_at.isoformat(),
                }
            }
            await self.channel_layer.group_send(f"thread_{thread_id}", {"type":"broadcast", "payload":payload})
        elif t == "edit":
            msg = await _edit_message(int(content["message_id"]), self.user.id, content["content"])
            payload = {"type":"chat.message","event":"edit","data":{
                "id": msg.id, "thread_id": msg.thread_id, "content": msg.content, "edited_at": msg.edited_at.isoformat()
            }}
            await self.channel_layer.group_send(f"thread_{msg.thread_id}", {"type":"broadcast","payload":payload})
        elif t == "recall":
            msg = await _recall_message(int(content["message_id"]), self.user.id)
            payload = {"type":"chat.message","event":"recall","data":{
                "id": msg.id, "thread_id": msg.thread_id, "recalled_at": msg.recalled_at.isoformat()
            }}
            await self.channel_layer.group_send(f"thread_{msg.thread_id}", {"type":"broadcast","payload":payload})

    async def broadcast(self, event):
        await self.send_json(event["payload"])

    async def disconnect(self, code):
        if hasattr(self, "room"):
            await self.channel_layer.group_discard(self.room, self.channel_name)
