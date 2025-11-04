# -*- coding: utf-8 -*-
from django.urls import re_path
from .consumers import TeamRoomConsumer, ChatRoomConsumer

# Channels 的 URLRouter 约定：pattern 前面**不要**写 leading slash
websocket_urlpatterns = [
    # /ws/team/123/  （team 大房间，可选）
    re_path(r"^ws/team/(?P<team_id>\d+)/$", TeamRoomConsumer.as_asgi()),
    # /ws/chat/<room>/  —— 允许 slug 含点等字符，用 [^/]+ 匹配
    re_path(r"^ws/chat/(?P<room>[^/]+)/$", ChatRoomConsumer.as_asgi()),
]