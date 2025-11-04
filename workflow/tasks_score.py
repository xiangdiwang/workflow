# filename: workflow/tasks_score.py
from __future__ import annotations
from typing import Dict, Iterable, Tuple
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model

from .models_scoring import ScoreRun, ScoringLog, EmployeeFeatureView

User = get_user_model()

# 评分函数（可按需替换）
def _calc_score_from_features(feat: Dict, weights: Dict[str, float]) -> Tuple[float, Dict]:
    # 兜底特征名（视图里已有的字段）
    task_done  = float(feat.get("task_done_rate_30d") or 0.0)         # 完成率 [0,1]
    daily_rate = float(feat.get("daily_submit_rate_30d") or 0.0)      # 日报率 [0,1]
    resp_inv   = float(feat.get("resp_speed_30d_inv") or 0.0)         # 响应速度(倒数) [0,1] 小越好

    # 默认权重
    w = {
        "task_done": 0.5,
        "daily_rate": 0.3,
        "resp": 0.2,
        **(weights or {}),
    }

    # 归一化（保证 0..1）
    def clamp01(x: float) -> float:
        return 0.0 if x is None else max(0.0, min(1.0, x))

    s = (
        w["task_done"] * clamp01(task_done)
        + w["daily_rate"] * clamp01(daily_rate)
        + w["resp"] * (1.0 - clamp01(resp_inv))
    )
    score = round(float(s), 4)
    used = {
        "task_done_rate_30d": task_done,
        "daily_submit_rate_30d": daily_rate,
        "resp_speed_30d_inv": resp_inv,
    }
    return score, used


def _iter_targets(run: ScoreRun) -> Iterable[int]:
    """确定此批需要计算的 user_id 列表。优先 params.user_ids；否则取特征视图里出现过的用户（上限保护）。"""
    p = run.params or {}
    user_ids = p.get("user_ids") or []
    if user_ids:
        return user_ids
    qs = EmployeeFeatureView.objects.values_list("user_id", flat=True)[:10000]
    return list(qs)


def start_score_batch(run_id: int):
    """
    Celery 入口（确保在 Celery worker 中调用）。
    记得在 celery worker 日志里看进度：govflow-backend-celery-worker-1
    """
    run = ScoreRun.objects.select_for_update().get(pk=run_id)
    if run.status in (ScoreRun.Status.DONE, ScoreRun.Status.RUNNING):
        return

    run.status = ScoreRun.Status.RUNNING
    run.started_at = timezone.now()
    run.total = 0
    run.processed = 0
    run.success = 0
    run.failed = 0
    run.save(update_fields=["status", "started_at", "total", "processed", "success", "failed", "updated_at"])

    window = int((run.params or {}).get("window") or 30)
    weights = (run.params or {}).get("weights") or {}

    try:
        targets = list(_iter_targets(run))
        run.total = len(targets)
        run.save(update_fields=["total", "updated_at"])

        for uid in targets:
            run.processed += 1
            try:
                feat = EmployeeFeatureView.objects.filter(user_id=uid).values().first() or {}
                score, used = _calc_score_from_features(feat, weights)
                with transaction.atomic():
                    ScoringLog.objects.create(
                        run=run,
                        user_id=uid,
                        window=window,
                        features=used,
                        weights=weights,
                        score=score,
                        label="kpi",
                    )
                run.success += 1
            except Exception as e:
                with transaction.atomic():
                    ScoringLog.objects.create(
                        run=run,
                        user_id=uid,
                        window=window,
                        features={},
                        weights=weights,
                        score=None,
                        label="kpi",
                        error=str(e)[:2000],
                    )
                run.failed += 1

            # 适时刷进度
            if run.processed % 50 == 0:
                run.save(update_fields=["processed", "success", "failed", "updated_at"])

        run.status = ScoreRun.Status.DONE
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at", "processed", "success", "failed", "updated_at"])
    except Exception:
        run.status = ScoreRun.Status.FAILED
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at", "updated_at"])
        raise

