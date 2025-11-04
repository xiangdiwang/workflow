from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.html import strip_tags
from django.core.mail import EmailMultiAlternatives
from ..models import Notification, Announcement

User = get_user_model()

def fanout_users_for(obj: Announcement):
    qs = User.objects.none()
    if obj.aud_groups.exists():
        qs = qs | User.objects.filter(groups__in=obj.aud_groups.all())
    if obj.aud_users.exists():
        qs = qs | obj.aud_users.all()
    # 如需按 Tag -> 用户映射，可在此扩展
    return qs.distinct()

def create_inapp_notifications(users, verb, title, payload):
    Notification.objects.bulk_create(
        [Notification(user=u, verb=verb, title=title, payload=payload) for u in users],
        ignore_conflicts=True
    )

def send_email(users, subject, html):
    if not getattr(settings, "EMAIL_HOST", None):
        return
    for u in users:
        if not u.email:
            continue
        msg = EmailMultiAlternatives(subject, strip_tags(html), to=[u.email])
        msg.attach_alternative(html, "text/html")
        msg.send(fail_silently=True)

def send_webhook(text):
    # 可用 Slack/飞书/企业微信：settings.IM_WEBHOOK_URL
    import requests
    url = getattr(settings, "IM_WEBHOOK_URL", None)
    if not url:
        return
    try:
        requests.post(url, json={"text": text}, timeout=3)
    except Exception:
        pass

def fanout_announcement(ann: Announcement):
    users = fanout_users_for(ann)
    create_inapp_notifications(users, "announcement", ann.title, {"type": "announcement", "id": ann.id})
    # 邮件/IM 可选
    send_email(users, f"[Announcement] {ann.title}", f"<h3>{ann.title}</h3><div>{ann.body}</div>")
    send_webhook(f"Announcement: {ann.title}")
