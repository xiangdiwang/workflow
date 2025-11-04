from django.urls import re_path

# 兼容：你原来的 Notify / Chat 消费者
from . import consumers as base_consumers  # 期待有 consumers.NotifyConsumer / ChatConsumer
# 协作域 Team WS（/ws/team/<team_id>/）
from .consumers.team import TeamConsumer

# 合并为一个列表，避免被覆写
websocket_urlpatterns = [
    re_path(r"^ws/notify/$", base_consumers.NotifyConsumer.as_asgi()),
    re_path(r"^ws/chat/(?P<room>[-\w]+)/$", base_consumers.ChatConsumer.as_asgi()),
    re_path(r"^ws/team/(?P<team_id>\d+)/$", TeamConsumer.as_asgi()),
]