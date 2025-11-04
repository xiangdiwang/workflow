# workflow/urls_ai.py
from django.urls import path
from rest_framework.routers import DefaultRouter
from .views_ai_chat import (
    AiChatSessionViewSet, ai_session_stream_alias, ai_session_delete_alias,
    DocAskView,
)

router = DefaultRouter()
router.register(r'ai/chat/sessions', AiChatSessionViewSet, basename='ai-chat-session')

urlpatterns = [
    # 兼容老路径：/api/ai/sessions/**
    path('ai/sessions/', AiChatSessionViewSet.as_view({'get': 'list', 'post': 'create'})),
    path('ai/sessions/<int:pk>/', AiChatSessionViewSet.as_view({'get': 'retrieve', 'delete': 'destroy'})),
    path('ai/sessions/<int:pk>/messages', AiChatSessionViewSet.as_view({'post': 'create_message'})),
    path('ai/sessions/<int:sid>/stream/', ai_session_stream_alias),
    path('ai/sessions/<int:sid>/delete', ai_session_delete_alias),

    # 文档问答
    path('ai/doc/ask', DocAskView.as_view()),
]

urlpatterns += router.urls
