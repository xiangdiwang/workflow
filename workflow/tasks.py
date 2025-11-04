from celery import shared_task
from django.core.management import call_command
from django.utils import timezone
from django.apps import apps
from django.db import transaction
from django.conf import settings
import logging

logger = logging.getLogger(__name__)

# ====== 现有任务（保留） ======
@shared_task
def rebuild_features_and_dept_metrics():
    try:
        call_command("build_features_latest")
        logger.info("features/dept_metrics rebuilt at %s", timezone.now())
    except Exception as e:
        logger.exception("rebuild_features_and_dept_metrics failed: %s", e)
        raise

@shared_task
def collect_news_task(since_hours=72):
    try:
        call_command("collect_news", since_hours=since_hours)
        logger.info("collect_news done (since_hours=%s) at %s", since_hours, timezone.now())
    except Exception as e:
        logger.exception("collect_news_task failed: %s", e)
        raise

# ====== 兼容 settings 里的 beat 名称（避免未注册任务报错） ======
@shared_task(name="workflow.tasks.fetch_news")
def fetch_news():
    try:
        call_command("collect_news", since_hours=72)
    except Exception:
        logger.exception("fetch_news failed")

@shared_task(name="workflow.tasks.fetch_news_images")
def fetch_news_images(since_hours=72):
    """
    No-op 占位，避免 Celery 调用不存在的管理命令报错。
    若你后续实现了图片补全逻辑，可在此处调用真正的函数或管理命令。
    """
    logger.warning("[fetch_news_images] skipped (no management command). since_hours=%s", since_hours)
    return {"ok": True, "skipped": True, "since_hours": since_hours}

# ====== Sprint1：每日 Standup 提醒（最小可用：仅日志；可扩为站内信/邮件） ======
@shared_task(name="workflow.tasks.team_standup_reminder")
def team_standup_reminder():
    try:
        TeamMember = apps.get_model("workflow", "TeamMember")
        ProgressUpdate = apps.get_model("workflow", "ProgressUpdate")
        today = timezone.now().date()
        team_ids = TeamMember.objects.values_list("team_id", flat=True).distinct()
        for tid in team_ids:
            members = list(TeamMember.objects.filter(team_id=tid).values_list("user_id", flat=True))
            done = set(
                ProgressUpdate.objects.filter(task__project__team_id=tid, created_at__date=today)
                .values_list("author_id", flat=True)
            )
            missing = [uid for uid in members if uid not in done]
            if missing:
                logger.info("[standup %s] missing users: %s", tid, missing)
        return {"ok": True}
    except Exception:
        logger.exception("team_standup_reminder failed")
        return {"ok": False}

# ====== Sprint1：每日 0 点项目快照（幂等，避免 UNIQUE 冲突） ======
@shared_task(name="workflow.tasks.project_daily_snapshot")
def project_daily_snapshot():
    try:
        Snapshot = apps.get_model("workflow", "ProjectMetricSnapshot")
        Project = apps.get_model("workflow", "Project")
        Task = apps.get_model("workflow", "Task")
    except LookupError:
        logger.exception("project_daily_snapshot failed: model not found")
        return {"ok": False, "error": "model_not_found"}

    today = timezone.localdate()
    created = 0
    updated = 0

    # 取模型的所有字段名（用于兼容不同命名）
    model_field_names = {f.name for f in Snapshot._meta.get_fields()}

    # 识别日期字段（优先顺序）
    date_field = next((f for f in ["date", "snapshot_date", "day", "for_date", "created_at"] if f in model_field_names), "date")

    # 统计并写入（幂等 update_or_create）
    for p in Project.objects.all():
        base = Task.objects.filter(project_id=p.id)
        cnt_todo = base.filter(status="todo").count()
        cnt_doing = base.filter(status="doing").count()
        cnt_done = base.filter(status="done").count()
        cnt_blocked = base.filter(status="blocked").count()

        # 计数字段兼容映射（按存在的第一个字段名写入）
        defaults = {}

        # 团队信息（如果模型包含 team */team_id）
        if "team_id" in model_field_names:
            defaults["team_id"] = getattr(p, "team_id", None)
        elif "team" in model_field_names:
            defaults["team"] = getattr(p, "team", None)

        # 四类计数的字段兼容
        synonyms = {
            "todo": ["todo", "to_do", "backlog", "open"],
            "doing": ["doing", "in_progress", "wip"],
            "done": ["done", "closed", "completed"],
            "blocked": ["blocked", "blockers"],
        }
        values = {"todo": cnt_todo, "doing": cnt_doing, "done": cnt_done, "blocked": cnt_blocked}

        for key, candidates in synonyms.items():
            for cand in candidates:
                if cand in model_field_names:
                    defaults[cand] = values[key]
                    break  # 该类计数只写一个匹配字段

        # 幂等写入：project_id + date_field 作为唯一键
        lookup = {"project_id": p.id, date_field: today}

        try:
            with transaction.atomic():
                obj, was_created = Snapshot.objects.update_or_create(
                    **lookup,
                    defaults=defaults,
                )
                created += int(was_created)
                updated += int(not was_created)
        except Exception as e:
            logger.exception("project_daily_snapshot upsert failed for project %s: %s", p.id, e)

    logger.info("[project_daily_snapshot] date=%s, created=%s, updated=%s", today, created, updated)
    return {"ok": True, "date": str(today), "created": created, "updated": updated}

