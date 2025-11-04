# workflow/signals.py
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model

from .models import Survey

User = get_user_model()

@receiver(post_save, sender=Survey)
def send_survey_notifications(sender, instance: Survey, created, **kwargs):
    if not created:
        return
    # 收集受众：指定用户 + 组内用户；（标签受众如你有用户-标签关联，可在此补充）
    users = set(instance.aud_users.all())
    for g in instance.aud_groups.all():
        for u in g.user_set.all():
            users.add(u)

    if not users:
        # 未定向时：不推送或全员推送（二选一），这里默认不推送
        return

    try:
        from .models import Notification  # 按你的路径与命名
        objs = []
        for u in users:
            objs.append(Notification(
                recipient=u,            # 如果你的字段叫 user/target，请改这里
                verb="survey",
                payload={"type": "survey", "id": instance.id, "title": instance.title},
            ))
        Notification.objects.bulk_create(objs, ignore_conflicts=True)
    except Exception as e:
        # 兜底避免创建问卷被中断（可在日志中记录）
        pass
