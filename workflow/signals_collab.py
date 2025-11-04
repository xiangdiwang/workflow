# workflow/signals_collab.py  —— 最小改动版：对齐组名与事件名

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models_collab import ProgressUpdate, Meeting


def _broadcast(team_id: int, type_: str, payload: dict):
    """
    同时广播到两种组名，兼容 producer/consumer 的不同写法：
      - team-<id>
      - team.<id>
    事件类型用 TeamConsumer 能识别的：team.progress / team.meeting
    """
    ch = get_channel_layer()
    for g in (f"team-{team_id}", f"team.{team_id}"):
        async_to_sync(ch.group_send)(g, {"type": type_, "payload": payload})


@receiver(post_save, sender=ProgressUpdate)
def on_progress_created(sender, instance: ProgressUpdate, created, **kwargs):
    # 保持“新建进度时才推送”；若你希望修改也推送，可去掉 created 判断
    if not created:
        return

    team_id = instance.task.project.team_id
    payload = {
        "task_id":   instance.task_id,
        "percent":   instance.percent,
        "author":    getattr(getattr(instance, "author", None), "username", instance.author_id),
        "blockers":  instance.blockers,
        "content":   instance.content,
        "created_at": instance.created_at.isoformat() if getattr(instance, "created_at", None) else None,
    }
    # 发给 TeamConsumer，最终会下发给前端：{"type":"team.progress", ...}
    _broadcast(team_id, "team.progress", payload)


@receiver(post_save, sender=Meeting)
def on_meeting_saved(sender, instance: Meeting, created, **kwargs):
    team_id = instance.team_id
    payload = {
        "id":         instance.id,
        "title":      instance.title,
        "project_id": instance.project_id,
        "room_slug":  instance.room_slug,
        "start_at":   instance.start_at.isoformat() if instance.start_at else None,
        "end_at":     instance.end_at.isoformat() if instance.end_at else None,
        "action":     "created" if created else "updated",  # Consumer 会映射为 team.meeting_created/updated
    }
    # 发给 TeamConsumer；如需“会议结束”，把 action 改为 "ended"
    _broadcast(team_id, "team.meeting", payload)
