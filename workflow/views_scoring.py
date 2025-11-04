# coding: utf-8
from __future__ import annotations
import io
import json
import os
from pathlib import Path
from typing import Any, List, Dict, Optional
from datetime import timedelta

import joblib
import numpy as np
import pandas as pd
from django.http import JsonResponse, HttpRequest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

# ---- 全局懒加载缓存 ----
_MODEL_OBJ: Any = None
_MODEL_PATH: Optional[Path] = None
_MODEL_MTIME: Optional[float] = None


# ---------------------------
# 模型定位 / 懒加载
# ---------------------------
def _candidate_model_paths() -> List[Path]:
    """
    备选路径（按优先级）。支持环境变量 SCORING_MODEL_PATH 覆盖。
    优先使用当前部署软链 models/current/model.pkl。
    """
    cands: List[Path] = []
    envp = os.environ.get("SCORING_MODEL_PATH")
    if envp:
        cands.append(Path(envp))

    # 优先 current 软链；兼容旧路径
    cands.extend([
        Path("/app/models/current/model.pkl"),
        Path("models/current/model.pkl"),
        Path("/app/models/model.pkl"),
        Path("/app/model.pkl"),
        Path("models/model.pkl"),
        Path("model.pkl"),
    ])

    # 去重，保序
    seen: set[str] = set()
    out: List[Path] = []
    for p in cands:
        sp = str(p.resolve()) if p.is_absolute() else str(p)
        if sp not in seen:
            seen.add(sp)
            out.append(p)
    return out


def _load_model_if_needed() -> None:
    """懒加载模型；若文件更新过则重载。"""
    global _MODEL_OBJ, _MODEL_PATH, _MODEL_MTIME

    if _MODEL_OBJ is not None and _MODEL_PATH and _MODEL_PATH.exists():
        try:
            mtime = _MODEL_PATH.stat().st_mtime
            if _MODEL_MTIME == mtime:
                return
        except Exception:
            pass

    last_err: Optional[Exception] = None
    for p in _candidate_model_paths():
        try:
            rp = p if p.is_absolute() else Path.cwd() / p
            if rp.exists() and rp.is_file() and rp.stat().st_size > 0:
                obj = joblib.load(rp)  # 可用 mmap_mode='r'
                _MODEL_OBJ = obj
                _MODEL_PATH = rp
                _MODEL_MTIME = rp.stat().st_mtime
                return
        except Exception as e:
            last_err = e
            continue

    msg = "没有找到模型文件 (model.pkl/clf.pkl/estimator.pkl)"
    if last_err:
        msg += f"；最后错误：{type(last_err).__name__}: {last_err}"
    raise FileNotFoundError(msg)


# ---------------------------
# 请求解析 / 预测
# ---------------------------
def _parse_payload(body: bytes) -> pd.DataFrame:
    """支持多种请求格式 -> DataFrame"""
    if not body:
        raise ValueError("空请求体")

    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as e:
        raise ValueError(f"invalid json: {e}")

    # 支持三种结构：
    # 1) {"instances":[{...},{...}]}
    # 2) [{...},{...}]
    # 3) {...}
    if isinstance(data, dict) and "instances" in data:
        rows = data["instances"]
    elif isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = [data]
    else:
        raise ValueError("不支持的 payload 结构（期望 dict/list 或带 'instances' 的对象）")

    if not isinstance(rows, list) or not rows:
        raise ValueError("instances 为空")

    df = pd.DataFrame(rows)
    return df


def _predict_with_model(model: Any, X: pd.DataFrame) -> Dict[str, Any]:
    """通用预测封装：优先 predict_proba；否则 predict。"""
    out: Dict[str, Any] = {}
    try:
        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(X)
            if proba.ndim == 2 and proba.shape[1] == 2:
                out["proba"] = proba[:, 1].tolist()
            else:
                out["proba"] = proba.tolist()
        if hasattr(model, "predict"):
            pred = model.predict(X)
            if isinstance(pred, np.ndarray):
                pred = pred.tolist()
            out["pred"] = pred
        if not out:
            raise RuntimeError("模型不支持 predict/predict_proba")
        return out
    except Exception as e:
        raise RuntimeError(f"模型预测失败: {e}")


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def score(request: HttpRequest):
    """评分接口（保持你原有逻辑不变）"""
    try:
        _load_model_if_needed()
        df = _parse_payload(request.body)
        res = _predict_with_model(_MODEL_OBJ, df)
        return JsonResponse({
            "ok": True,
            "model_path": str(_MODEL_PATH),
            "n": len(df),
            **res,
        })
    except FileNotFoundError as e:
        return JsonResponse({"error": str(e)}, status=500)
    except ValueError as e:
        return JsonResponse({"error": f"invalid payload: {e}"}, status=400)
    except Exception as e:
        return JsonResponse({"error": f"scoring failed: {e}"}, status=500)


# ---------------------------
# 模型状态 / 元信息
# ---------------------------
def _current_dir() -> Path:
    base = Path("/app/models/current")
    if base.exists():
        return base
    alt = Path("models/current")
    return alt if alt.exists() else Path("/app/models")  # 兜底


def _read_current_meta() -> Dict[str, Any]:
    base = _current_dir()
    meta_p = base / "meta.joblib"
    if not meta_p.exists():
        return {}
    try:
        obj = joblib.load(meta_p)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_deployed_json() -> Dict[str, Any]:
    base = _current_dir()
    dep = base / "deployed.json"
    if not dep.exists():
        return {}
    try:
        return json.loads(dep.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _get_ci(meta: dict, *names):
    """
    case-insensitive 取值；支持 'a.b' 路径与多个候选名。
    """
    for raw in names:
        parts = raw.split(".")
        cur: Any = meta
        ok = True
        for p in parts:
            if not isinstance(cur, dict):
                ok = False
                break
            m = {k.lower(): k for k in cur.keys()}
            lk = p.lower()
            if lk in m:
                cur = cur[m[lk]]
            else:
                ok = False
                break
        if ok:
            return cur
    return None


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def model_status(request: HttpRequest):
    """简明总览：模型路径、部署信息、关键指标、混淆矩阵"""
    try:
        _load_model_if_needed()
    except Exception:
        # 模型加载失败也返回 meta/deployed，方便排查
        pass

    meta = _read_current_meta() or {}
    deployed = _read_deployed_json() or {}
    confusion = _get_ci(meta, "Confusion", "confusion", "metrics.Confusion", "metrics.confusion") or {}

    metrics = {
        "AUC":           _get_ci(meta, "AUC", "auc", "metrics.AUC", "metrics.auc"),
        "F1":            _get_ci(meta, "F1", "f1", "metrics.F1", "metrics.f1"),
        "Accuracy":      _get_ci(meta, "Accuracy", "accuracy", "metrics.Accuracy", "metrics.accuracy"),
        "Precision":     _get_ci(meta, "Precision", "precision", "metrics.Precision", "metrics.precision"),
        "Recall":        _get_ci(meta, "Recall", "recall", "metrics.Recall", "metrics.recall"),
        "threshold":     _get_ci(meta, "threshold", "Threshold", "metrics.threshold", "metrics.Threshold"),
        "DP_diff":       _get_ci(meta, "DP_diff", "dp_diff", "metrics.DP_diff", "metrics.dp_diff"),
        "EO_diff":       _get_ci(meta, "EO_diff", "eo_diff", "metrics.EO_diff", "metrics.eo_diff"),
        "used_fair":     _get_ci(meta, "used_fair", "usedFair", "metrics.used_fair", "metrics.usedFair"),
        "n_train":       _get_ci(meta, "n_train", "nTrain", "metrics.n_train", "metrics.nTrain"),
        "n_test":        _get_ci(meta, "n_test", "nTest", "metrics.n_test", "metrics.nTest"),
        "features_num":  _get_ci(meta, "features_num", "featuresNum", "metrics.features_num", "metrics.featuresNum"),
        "features_cat":  _get_ci(meta, "features_cat", "featuresCat", "metrics.features_cat", "metrics.featuresCat"),
        "min_group_size": _get_ci(meta, "min_group_size", "minGroupSize", "metrics.min_group_size", "metrics.minGroupSize"),
        "sensitive_cols": _get_ci(meta, "sensitive_cols", "sensitiveCols", "metrics.sensitive_cols", "metrics.sensitiveCols"),
        "rare_label":     _get_ci(meta, "rare_label", "rareLabel", "metrics.rare_label", "metrics.rareLabel"),
    }

    return JsonResponse({
        "ok": True,
        "model_path": str(_MODEL_PATH) if "_MODEL_PATH" in globals() and _MODEL_PATH else None,
        "deployed": deployed,
        "metrics": metrics,
        "confusion": confusion,
    })


# === 关键改动：meta 兜底 cat_values（从统一特征表统计 TopK） ===
from workflow.models_features import EmployeeFeaturesLatest

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def model_meta(request: HttpRequest):
    """
    完整 meta（原样返回 meta.joblib 内容）。若缺失 cat_values，则从 EmployeeFeaturesLatest
    为常见的分类列补齐 TopK 枚举，提升前端下拉体验。
    """
    meta = _read_current_meta() or {}
    cat_values = (meta.get("cat_values") or {}) if isinstance(meta, dict) else {}

    # 猜 cat 列：优先 meta['cat_cols']；没有就兜底常见列
    cat_cols = meta.get("cat_cols") or []
    if not cat_cols:
        cat_cols = [
            "gender", "marital_status", "region", "department", "job_level",
            "education_level", "study_mode", "school_country", "cn_tier", "usnews_bucket",
        ]

    need = [c for c in cat_cols if c not in cat_values]
    if need:
        MAX_K = 30
        for c in need:
            vals = (
                EmployeeFeaturesLatest.objects
                .exclude(**{f"{c}__isnull": True})
                .exclude(**{c: ""})
                .values_list(c, flat=True)
                .distinct()[:MAX_K]
            )
            cat_values[c] = [str(v) for v in vals if v is not None][:MAX_K]

        if isinstance(meta, dict):
            meta.setdefault("cat_values", {})
            meta["cat_values"].update(cat_values)

    return JsonResponse({"ok": True, "meta": meta})


# === 按用户评分（M1：无解释） ===
from ml.service import score_one

@api_view(["GET"])
@permission_classes([IsAuthenticated])  # 后续可收紧到 Manager/HR
def employee_score(request, pk: int):
    """
    返回顶层结构：ok / score / features / explain / ts
    方便前端直接展示画像与 Top-K 解释
    """
    try:
        result = score_one(pk)  # ml/service.py 中实现了完整逻辑
        return JsonResponse(result)
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)


# ---------------------------
# KPI 跑批接口（新增）
# ---------------------------
from .models_scoring import ScoreRun, ScoringLog
try:
    from .tasks_score import start_score_batch as _start_score_batch
except Exception:
    _start_score_batch = None


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def score_batch(request: HttpRequest):
    """
    新建一批评分任务：POST /api/score/batch
    body: { window?:30, weights?:{...}, user_ids?:[], team_id?:int, note?:str }
    """
    p = request.data or {}
    run = ScoreRun.objects.create(
        created_by=request.user,
        team_id=p.get("team_id"),
        params={
            "window": p.get("window") or 30,
            "weights": p.get("weights") or {},
            "user_ids": p.get("user_ids") or [],
        },
        note=p.get("note") or "",
        status=ScoreRun.Status.PENDING,
    )

    if _start_score_batch:
        try:
            _start_score_batch.delay(run.id)  # Celery 异步
        except Exception:
            _start_score_batch(run.id)        # 无 Celery 时同步兜底
    return Response({"ok": True, "run_id": run.id})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def score_batch_detail(request: HttpRequest, pk: int):
    """取进度与最新若干条结果：GET /api/score/batch/<id>"""
    try:
        run = ScoreRun.objects.get(pk=pk)
    except ScoreRun.DoesNotExist:
        return Response({"detail": "run not found"}, status=404)

    logs_qs = run.logs.order_by("-id")[:200]
    logs = [
        {
            "id": x.id,
            "user_id": x.user_id,
            "score": x.score,
            "error": x.error,
            "features": x.features,
            "created_at": x.created_at.isoformat(),
        }
        for x in logs_qs
    ]
    data = {
        "ok": True,
        "run": {
            "id": run.id,
            "status": run.status,
            "progress": run.progress,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "total": run.total,
            "processed": run.processed,
            "success": run.success,
            "failed": run.failed,
            "params": run.params,
            "note": run.note,
        },
        "logs": logs,
    }
    return Response(data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def score_current(request: HttpRequest):
    """
    拉取最新得分：
    GET /api/score/current?user=<id>&team=<id>&window=30
    - 若给 user：返回该用户的最新一条
    - 若给 team：返回最近一批（run.team_id=team）里每人的最新一条
    """
    user_id = request.GET.get("user")
    team_id = request.GET.get("team")
    if user_id:
        qs = ScoringLog.objects.filter(user_id=user_id).order_by("-id")[:1]
        item = qs.first()
        if not item:
            return Response({"ok": True, "items": []})
        return Response({
            "ok": True,
            "items": [{
                "user_id": item.user_id,
                "score": item.score,
                "features": item.features,
                "created_at": item.created_at.isoformat(),
                "run_id": item.run_id,
            }]
        })
    elif team_id:
        run = ScoreRun.objects.filter(team_id=team_id).order_by("-id").first()
        if not run:
            return Response({"ok": True, "items": []})
        items = [
            {"user_id": x.user_id, "score": x.score, "features": x.features,
             "created_at": x.created_at.isoformat(), "run_id": x.run_id}
            for x in run.logs.order_by("-id")[:1000]
        ]
        return Response({"ok": True, "items": items, "run_id": run.id})
    else:
        return Response({"ok": True, "items": []})


# ---------------------------
# KPI 概览（均值/分布/TopN，带缓存）
# ---------------------------
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def score_overview(request: HttpRequest):
    """
    GET /api/score/overview?team=<id>&window=30&bins=10&topn=5
    - team  可选：限定到最近 window 天内、指定团队（按 run.team_id）产生的记录
    - window可选：时间窗口（天），默认 30
    - bins  可选：直方图分桶，默认 10
    - topn  可选：Top/Bottom 取前 N，默认 5

    返回：
    {
      ok: true,
      team: 1|null,
      window: 30,
      updated_at: "...",
      summary: {count, avg, min, max, std},
      distribution: {bins: [边界...len=bins+1], counts: [len=bins]},
      top: {performers:[{user_id,score,created_at}], attention:[...]}  // 高分/低分
    }
    """
    # 参数
    team_id = request.GET.get("team")
    team_id = int(team_id) if team_id is not None and str(team_id).isdigit() else None
    window = request.GET.get("window")
    window = int(window) if window and str(window).isdigit() else 30
    bins = request.GET.get("bins")
    bins = int(bins) if bins and str(bins).isdigit() and int(bins) > 0 else 10
    topn = request.GET.get("topn")
    topn = int(topn) if topn and str(topn).isdigit() and int(topn) > 0 else 5

    # 缓存
    ck = f"score:overview:v1:team={team_id or 'all'}:win={window}:bins={bins}:top={topn}"
    cached = cache.get(ck)
    if cached:
        return Response(cached)

    # 数据范围
    since = timezone.now() - timedelta(days=window)
    qs = ScoringLog.objects.filter(created_at__gte=since)
    if team_id is not None:
        qs = qs.filter(run__team_id=team_id)

    # 按“每个用户最新一条”去重
    # 先按 user_id 升序、id 降序排列，再取首次出现
    rows = (qs.order_by("user_id", "-id")
              .values_list("user_id", "score", "created_at"))

    latest_by_user: Dict[int, Dict[str, Any]] = {}
    for uid, sc, ts in rows:
        if uid not in latest_by_user and sc is not None:
            latest_by_user[uid] = {"user_id": uid, "score": float(sc), "created_at": ts}

    scores = [v["score"] for v in latest_by_user.values()]
    count = len(scores)

    if count == 0:
        result = {
            "ok": True,
            "team": team_id,
            "window": window,
            "updated_at": timezone.now().isoformat(),
            "summary": {"count": 0, "avg": None, "min": None, "max": None, "std": None},
            "distribution": {"bins": [], "counts": []},
            "top": {"performers": [], "attention": []},
        }
        cache.set(ck, result, timeout=60)
        return Response(result)

    # 统计
    arr = np.asarray(scores, dtype=float)
    avg = float(np.mean(arr))
    mn = float(np.min(arr))
    mx = float(np.max(arr))
    std = float(np.std(arr)) if count > 1 else 0.0

    # 直方图
    if mx > mn:
        edges = np.linspace(mn, mx, num=bins + 1)
    else:
        # 所有分数相等，造一个极小区间
        eps = 1e-6
        edges = np.array([mn - eps, mx + eps])
    hist, edges = np.histogram(arr, bins=edges)
    counts = hist.astype(int).tolist()
    bin_edges = [float(x) for x in edges.tolist()]

    # TopN 高/低
    ordered = sorted(latest_by_user.values(), key=lambda x: x["score"], reverse=True)
    top_performers = [
        {"user_id": x["user_id"], "score": x["score"], "created_at": x["created_at"].isoformat()}
        for x in ordered[:topn]
    ]
    need_attention = [
        {"user_id": x["user_id"], "score": x["score"], "created_at": x["created_at"].isoformat()}
        for x in ordered[-topn:][::-1]  # 低分从小到大
    ]

    result = {
        "ok": True,
        "team": team_id,
        "window": window,
        "updated_at": timezone.now().isoformat(),
        "summary": {"count": count, "avg": round(avg, 4), "min": round(mn, 4), "max": round(mx, 4), "std": round(std, 4)},
        "distribution": {"bins": bin_edges, "counts": counts},
        "top": {"performers": top_performers, "attention": need_attention},
    }
    cache.set(ck, result, timeout=60)
    return Response(result)



