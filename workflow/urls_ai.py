# -*- coding: utf-8 -*-
# workflow/urls_ai.py
from django.urls import path
from rest_framework.routers import DefaultRouter

from .views_ai import (
    ChatView,             # 直连聊天（无会话）
    DocUploadView,        # 文档上传
    DocAskView,           # 文档问答
    MeetingSummarizeView, # 会议纪要
)

# 这里是 ViewSet + 别名函数（注意：不是类视图）
from .views_ai_chat import (
    AiChatSessionViewSet,
    ai_session_stream_alias,
    ai_session_delete_alias,
)

# 用 router 挂载会话的 list/create/retrieve/destroy（无尾斜杠风格）
router = DefaultRouter(trailing_slash=False)
router.register(r"ai/chat/sessions", AiChatSessionViewSet, basename="ai-chat-sessions")

urlpatterns = [
    # ===== 直连聊天（无会话）=====
    path("ai/chat",  ChatView.as_view()),
    path("ai/chat/", ChatView.as_view()),
    # 兼容短路径
    path("chat",  ChatView.as_view()),
    path("chat/", ChatView.as_view()),

    # ===== 会话消息发送（JSON 或 multipart；与 api.ts 的 variants 匹配）=====
    path("ai/chat/sessions/<int:pk>/messages",  AiChatSessionViewSet.as_view({"post": "create_message"})),
    path("ai/chat/sessions/<int:pk>/messages/", AiChatSessionViewSet.as_view({"post": "create_message"})),
    # 兼容别名（/api/ai/sessions/...）
    path("ai/sessions/<int:pk>/messages",  AiChatSessionViewSet.as_view({"post": "create_message"})),
    path("ai/sessions/<int:pk>/messages/", AiChatSessionViewSet.as_view({"post": "create_message"})),

    # ===== 显式流式路由（等价于 messages?stream=1）=====
    path("ai/chat/sessions/<int:pk>/stream",  ai_session_stream_alias),
    path("ai/chat/sessions/<int:pk>/stream/", ai_session_stream_alias),
    path("ai/sessions/<int:pk>/stream",  ai_session_stream_alias),
    path("ai/sessions/<int:pk>/stream/", ai_session_stream_alias),

    # ===== 会话删除的兼容别名（POST /delete）=====
    path("ai/chat/sessions/<int:pk>/delete",  ai_session_delete_alias),
    path("ai/chat/sessions/<int:pk>/delete/", ai_session_delete_alias),
    path("ai/sessions/<int:pk>/delete",  ai_session_delete_alias),
    path("ai/sessions/<int:pk>/delete/", ai_session_delete_alias),

    # ===== 文档上传（去重后的统一集合）=====
    path("ai/doc/upload",   DocUploadView.as_view()),
    path("ai/doc/upload/",  DocUploadView.as_view()),
    path("ai/docs/upload",  DocUploadView.as_view()),
    path("ai/docs/upload/", DocUploadView.as_view()),
    # 兼容短路径
    path("doc/upload",   DocUploadView.as_view()),
    path("doc/upload/",  DocUploadView.as_view()),

    # ===== 文档问答 =====
    path("ai/doc/ask",   DocAskView.as_view()),
    path("ai/doc/ask/",  DocAskView.as_view()),
    # 兼容短路径
    path("doc/ask",   DocAskView.as_view()),
    path("doc/ask/",  DocAskView.as_view()),

    # ===== 会议纪要 =====
    path("ai/meeting/summarize",  MeetingSummarizeView.as_view()),
    path("ai/meeting/summarize/", MeetingSummarizeView.as_view()),
    # 兼容短路径
    path("meeting/summarize",  MeetingSummarizeView.as_view()),
    path("meeting/summarize/", MeetingSummarizeView.as_view()),
]

# 将 router 自动生成的 list/create/retrieve/destroy 路由合并进来
urlpatterns += router.urls


