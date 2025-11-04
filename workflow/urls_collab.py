# workflow/urls_collab.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from django.http import HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt

# ---- 业务视图 ----
from .views_collab import (
    TeamViewSet, ProjectViewSet, TaskViewSet, MeetingViewSet,
    project_overview, team_standup_today,
    project_metric_snapshots, project_metric_snapshots_ping,
)

from .views_ai_daily import DailyDraftView
from .views_files import PresignView, CommitView, DownloadView, MyFilesView

# ---- 聊天视图 ----
from .views_chat import ThreadViewSet, MessageViewSet

# ---- 评分视图 ----
from . import views_scoring

# =======================
# Routers
# =======================
router = DefaultRouter()
router.register(r"teams", TeamViewSet, basename="collab-team")
router.register(r"projects", ProjectViewSet, basename="collab-project")
router.register(r"tasks", TaskViewSet, basename="collab-task")
router.register(r"meetings", MeetingViewSet, basename="collab-meeting")

chat_router = DefaultRouter()
chat_router.register(r"chat/threads", ThreadViewSet, basename="chat-thread")

# =======================
# 兼容包装：/api/collab/snapshots?project_id=1&days=30
# =======================
@csrf_exempt
def snapshots_query(request, *args, **kwargs):
    pid = request.GET.get("project_id")
    try:
        pk = int(pid)
    except (TypeError, ValueError):
        return HttpResponseBadRequest("project_id is required and must be int")
    # 复用已有实现（视图签名是 pk）
    return project_metric_snapshots(request, pk=pk)

# 适配 /projects/<int:pk>/overview 到 project_overview(project_id=..)
def project_overview_pk(request, pk: int, *args, **kwargs):
    return project_overview(request, project_id=pk)

# =======================
# URL patterns
# =======================
urlpatterns = [
    # DRF 基础路由
    path("", include(router.urls)),
    path("", include(chat_router.urls)),

    # Kanban 子路由（提供 /api/collab/kanban/cards 等）
    path("", include("workflow.urls_kanban")),

    # ----- 兼容 snapshots（query 传参版本）-----
    path("snapshots",  snapshots_query, name="collab-snapshots"),
    path("snapshots/", snapshots_query),

    # ----- 项目 / 团队函数式接口（双写尾斜杠）-----
    path("projects/<int:project_id>/overview/", project_overview, name="project-overview"),
    path("projects/<int:project_id>/overview",  project_overview),
    # 兼容老写法：/projects/<int:pk>/overview
    path("projects/<int:pk>/overview/", project_overview_pk),
    path("projects/<int:pk>/overview",  project_overview_pk),

    path("teams/<int:team_id>/standup/today/", team_standup_today, name="team-standup-today"),
    path("teams/<int:team_id>/standup/today",  team_standup_today),

    # 项目度量（按 pk）
    path("projects/<int:pk>/metrics/", project_metric_snapshots, name="project-metrics"),
    path("projects/<int:pk>/metrics",  project_metric_snapshots),

    path("projects/<int:pk>/metrics/ping/", project_metric_snapshots_ping, name="project-metrics-ping"),
    path("projects/<int:pk>/metrics/ping",  project_metric_snapshots_ping),

    # ----- 聊天消息列表/发送（按线程）（双写）-----
    path(
        "chat/threads/<int:thread_id>/messages/",
        MessageViewSet.as_view({"get": "list", "post": "create"}),
        name="chat-messages",
    ),
    path(
        "chat/threads/<int:thread_id>/messages",
        MessageViewSet.as_view({"get": "list", "post": "create"}),
    ),

    # ----- AI 日报与文件直传（双写）-----
    path("ai/daily/draft",  DailyDraftView.as_view(), name="ai-daily-draft"),
    path("ai/daily/draft/", DailyDraftView.as_view()),

    path("files/presign",   PresignView.as_view(), name="files-presign"),
    path("files/presign/",  PresignView.as_view()),

    path("files/commit",    CommitView.as_view(), name="files-commit"),
    path("files/commit/",   CommitView.as_view()),

    path("files/<int:file_id>/download",   DownloadView.as_view(), name="files-download"),
    path("files/<int:file_id>/download/",  DownloadView.as_view()),

    path("files/list",   MyFilesView.as_view(), name="files-list"),
    path("files/list/",  MyFilesView.as_view()),

    # ----- 评分接口（与你的 api_score.ts 路径匹配：/api/collab/score/**）-----
    path("score/batch",          views_scoring.score_batch,         name="score-batch"),
    path("score/batch/<int:pk>", views_scoring.score_batch_detail,  name="score-batch-detail"),
    path("score/current",        views_scoring.score_current,       name="score-current"),
    path("score/overview",       views_scoring.score_overview,      name="score-overview"),
]


