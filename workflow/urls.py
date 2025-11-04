from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views_goals import GoalViewSet

# === ViewSets ===
from .views import (
    RequestViewSet,
    RequestCommentViewSet,
    RequestAttachmentViewSet,
    SurveyViewSet,
    EmployeeStaticProfileViewSet,
    EmployeeDynamicSnapshotViewSet,
)
from .views_ann import AnnouncementViewSet, NotificationViewSet
from .views_org import DepartmentViewSet, DepartmentMemberViewSet, department_scope_users
from .views_chat import ThreadViewSet, MessageViewSet
from . import views_me, views_home, views_misc, views_daily, views_settings, views_counts, views_users
from .views_people import EmployeeProfileViewSet, PerformanceReviewViewSet, TrainingRecordViewSet
from .views_meetings import MeetingViewSet
from .views_kanban import TaskViewSet

# === Auth ===
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

# === Scoring ===
from scoring import views as scoring_views
from workflow.views_scoring import model_status, model_meta, employee_score


# ------------------------------------------------------------------------------
# 主 Router：/api/...
# ------------------------------------------------------------------------------
router = DefaultRouter()
router.register(r"requests", RequestViewSet, basename="request")
router.register(r"announcements", AnnouncementViewSet, basename="announcement")
router.register(r"notifications", NotificationViewSet, basename="notification")
router.register(r"surveys", SurveyViewSet, basename="survey")
router.register(r"profiles", EmployeeStaticProfileViewSet, basename="profiles")
router.register(r"snapshots", EmployeeDynamicSnapshotViewSet, basename="snapshots")

# 组织管理
router.register(r"org/departments", DepartmentViewSet, basename="org-department")
router.register(r"org/department-members", DepartmentMemberViewSet, basename="org-dept-member")

# 聊天（/api/chat/threads/...）
router.register(r"chat/threads", ThreadViewSet, basename="chat-threads")

# People
router.register(r"people/profiles", EmployeeProfileViewSet, basename="people-profile")
router.register(r"people/reviews", PerformanceReviewViewSet, basename="people-review")
router.register(r"people/trainings", TrainingRecordViewSet, basename="people-training")

# Meetings / Kanban
router.register(r"meetings", MeetingViewSet, basename="meetings")
router.register(r"kanban/cards", TaskViewSet, basename="kanban-cards")
router.register(r'goals', GoalViewSet, basename='goals')


# ------------------------------------------------------------------------------
# 兼容 Router：/api/collab/...   （为前端使用了 /api/collab/chat/... 的情况提供等价路由）
# ------------------------------------------------------------------------------
collab_router = DefaultRouter()
collab_router.register(r"chat/threads", ThreadViewSet, basename="collab-chat-threads")


urlpatterns = [
    # === 基础 REST 前缀：/api/...
    path("", include(router.urls)),
    # 其它 collab 子模块
    path("collab/", include("workflow.urls_collab")),
    # 同步导出 /api/collab/chat/... 的等价路由
    path("collab/", include(collab_router.urls)),

    # === Requests 状态迁移 ===
    path(
        "requests/<int:pk>/transition/",
        RequestViewSet.as_view({"post": "transition"}),
        name="request-transition",
    ),
    path(
        "requests/<int:request_pk>/comments/",
        RequestCommentViewSet.as_view({"get": "list", "post": "create"}),
        name="request-comments",
    ),
    path(
        "requests/<int:request_pk>/attachments/",
        RequestAttachmentViewSet.as_view({"get": "list", "post": "create"}),
        name="request-attachments",
    ),

    # === 个人信息 & 头像 ===
    path("me/", views_me.me, name="me"),
    path("me/avatar/", views_me.me_avatar, name="me-avatar"),
    path("users/lite/", views_me.users_lite, name="users-lite"),

    # === 首页 tiles ===
    path("home/tiles", views_home.tiles, name="home-tiles"),
    path("home/tiles/", views_home.tiles, name="home-tiles-slash"),
    path("home/widgets/layout/", views_home.update_home_layout),
    path("home/widgets", views_home.tiles, name="home-widgets"),
    path("home/widgets/", views_home.tiles),

    # === Hero Intro ===
    path("home/hero/", views_home.hero_intro_get, name="home-hero-get"),
    path("home/hero/set/", views_home.hero_intro_set, name="home-hero-set"),

    # === 健康检查 ===
    path("health/", views_misc.health),

    # === Daily ===
    path("daily/today/summary", views_daily.today_summary, name="daily-today-summary"),
    path("daily/today/summary/", views_daily.today_summary),
    path("daily/pending_review_count", views_daily.pending_review_count, name="daily-pending-review-count"),
    path("daily/pending_review_count/", views_daily.pending_review_count),

    # 早报
    path("daily/plans/", views_daily.plan_upsert, name="daily-plan-upsert"),
    path("daily/plans/<int:pk>/submit/", views_daily.plan_submit, name="daily-plan-submit"),
    path("daily/plans/<int:pk>/approve/", views_daily.plan_approve, name="daily-plan-approve"),
    path("daily/plans/<int:pk>/reject/", views_daily.plan_reject, name="daily-plan-reject"),

    # 晚报
    path("daily/reports/", views_daily.report_upsert, name="daily-report-upsert"),
    path("daily/reports/<int:pk>/submit/", views_daily.report_submit, name="daily-report-submit"),
    path("daily/reports/<int:pk>/approve/", views_daily.report_approve, name="daily-report-approve"),
    path("daily/reports/<int:pk>/reject/", views_daily.report_reject, name="daily-report-reject"),

    # Daily 配置
    path("daily/config", views_daily.daily_config_get, name="daily-config-get"),
    path("daily/config/update", views_daily.daily_config_update, name="daily-config-update"),

    # === Settings（Brand + Daily）===
    path("settings", views_settings.settings_root, name="settings-root"),
    path("settings/", views_settings.settings_root),

    # === 部门组织管理辅助 ===
    path("org/departments/<int:pk>/scope-users/", department_scope_users, name="department-scope-users"),

    # === 组织成员兼容路由 + 徽标端点 + 新闻置顶 ===
    path(
        "org/departments/<int:dept_id>/members/",
        DepartmentMemberViewSet.as_view({"get": "list_by_department", "post": "create_in_department"}),
        name="org-dept-members-by-dept",
    ),
    path(
        "org/departments/<int:dept_id>/members/<int:user_id>/",
        DepartmentMemberViewSet.as_view({"delete": "destroy_in_department"}),
        name="org-dept-members-destroy-in-dept",
    ),
    path("announcements/unread_count/", views_counts.announcements_unread_count),
    path("surveys/pending_count/", views_counts.surveys_pending_count),

    # === 新闻 ===
    path("news/topics", views_home.news_topics, name="news-topics"),
    path("news/topics/", views_home.news_topics),
    path("news/items", views_home.news_items, name="news-items"),
    path("news/items/", views_home.news_items),
    path("news/items/<int:pk>/pin/", views_home.news_pin, name="news-item-pin"),
    path("news/items/<int:pk>/unpin/", views_home.news_unpin, name="news-item-unpin"),

    # === 聊天：历史消息 + 发送（支持有/无尾斜杠；/api 与 /api/collab 都可用） ===
    path("chat/threads/<int:thread_id>/messages",  MessageViewSet.as_view({"get": "list", "post": "create"})),
    path("chat/threads/<int:thread_id>/messages/", MessageViewSet.as_view({"get": "list", "post": "create"})),
    path("collab/chat/threads/<int:thread_id>/messages",  MessageViewSet.as_view({"get": "list", "post": "create"})),
    path("collab/chat/threads/<int:thread_id>/messages/", MessageViewSet.as_view({"get": "list", "post": "create"})),

    # 删除消息（撤回）
    path("chat/threads/<int:thread_id>/messages/<int:pk>/", MessageViewSet.as_view({"delete": "destroy"})),
    path("collab/chat/threads/<int:thread_id>/messages/<int:pk>/", MessageViewSet.as_view({"delete": "destroy"})),

    # === 聊天：已读标记（同样双写） ===
    path("chat/threads/<int:pk>/read",  ThreadViewSet.as_view({"post": "mark_read"})),
    path("chat/threads/<int:pk>/read/", ThreadViewSet.as_view({"post": "mark_read"})),
    path("collab/chat/threads/<int:pk>/read",  ThreadViewSet.as_view({"post": "mark_read"})),
    path("collab/chat/threads/<int:pk>/read/", ThreadViewSet.as_view({"post": "mark_read"})),

    # === 私聊用户搜索 ===
    path("users/search",  views_users.search_users, name="users-search"),
    path("users/search/", views_users.search_users, name="users-search-slash"),

    # === Scoring（老接口） ===
    path("score", scoring_views.score),
    path("score_user", scoring_views.score_user),
    path("healthz", scoring_views.healthz),

    # === JWT ===
    path("token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),

    # === Scoring（workflow.views_scoring） ===
    path("scoring/model_status", model_status, name="model-status"),
    path("scoring/model_status/", model_status, name="model-status-slash"),
    path("scoring/model_meta", model_meta, name="model-meta"),
    path("scoring/model_meta/", model_meta, name="model-meta-slash"),
    path("employees/<int:pk>/score", employee_score, name="employee-score"),
]

# === 开发模式静态 /media/ ===
from django.conf import settings as django_settings
from django.conf.urls.static import static
if django_settings.DEBUG:
    urlpatterns += static(django_settings.MEDIA_URL, document_root=django_settings.MEDIA_ROOT)
