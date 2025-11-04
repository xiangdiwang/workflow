# -*- coding: utf-8 -*-
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.contrib.auth import get_user_model

from ..models_scoring import ScoringAudit, EmployeeFeatureView

User = get_user_model()

# -----------------------------
# Types
# -----------------------------
@dataclass
class ScoreResult:
    score: float
    risk_band: str
    explanation: List[Dict[str, Any]]  # 来自学生模型（Top因子，非敏感）
    fairness: Dict[str, Any]
    version: str

# -----------------------------
# Module-level caches
# -----------------------------
_MODEL_CACHE: Dict[str, Any] = {}
_COLS_CACHE: Dict[str, List[str]] = {}

# -----------------------------
# Internal utils
# -----------------------------
def _load_model_bundle() -> Tuple[Dict[str, Any], Dict[str, List[str]]]:
    """
    返回:
      bundle: {"teacher": estimator, "student": estimator, "meta": dict}
      cols:   {"SENSITIVE_COLS": [...], "NUM_COLS": [...], "CAT_COLS": [...]}
    """
    global _MODEL_CACHE, _COLS_CACHE
    if _MODEL_CACHE and _COLS_CACHE:
        return _MODEL_CACHE, _COLS_CACHE

    base = str(getattr(settings, "SCORING_MODEL_DIR", "models/scheme_d"))
    teacher_path = os.path.join(base, "teacher_fair.joblib")
    student_path = os.path.join(base, "student_explainer.joblib")
    meta_path = os.path.join(base, "meta.joblib")

    if not (os.path.exists(teacher_path) and os.path.exists(student_path) and os.path.exists(meta_path)):
        raise RuntimeError(
            f"模型文件缺失，请确认 SCORING_MODEL_DIR 指向的目录下存在 "
            f"'teacher_fair.joblib'、'student_explainer.joblib' 和 'meta.joblib'。当前: {base}"
        )

    teacher = joblib.load(teacher_path)
    student = joblib.load(student_path)
    meta = joblib.load(meta_path)

    # 从 meta 动态读取列名，避免硬编码
    required_keys = ["SENSITIVE_COLS", "NUM_COLS", "CAT_COLS"]
    for k in required_keys:
        if k not in meta or not isinstance(meta[k], list):
            raise RuntimeError(f"meta.joblib 中缺少或格式错误: {k}")

    _MODEL_CACHE = {"teacher": teacher, "student": student, "meta": meta}
    _COLS_CACHE = {
        "SENSITIVE_COLS": meta["SENSITIVE_COLS"],
        "NUM_COLS": meta["NUM_COLS"],
        "CAT_COLS": meta["CAT_COLS"],
    }
    return _MODEL_CACHE, _COLS_CACHE


def _band(score: float) -> str:
    if score >= 80:
        return "High"
    if score >= 60:
        return "Medium"
    return "Low"


def _explain_student(student, row_df: pd.DataFrame, topk: int = 5) -> List[Dict[str, Any]]:
    """
    用学生模型（不含敏感特征）给出 Top 因子贡献。
    这里按线性模型系数 × 预处理后的输入值近似贡献，便于快速上线。
    """
    clf = student.named_steps.get("clf")
    pre = student.named_steps.get("pre")

    if clf is None or pre is None:
        return []

    x = pre.transform(row_df)

    # 组装特征名：数值列 + 类别 OneHot 展开名
    feature_names: List[str] = []
    # 数值列名
    num_names = list(pre.transformers_[0][2])
    feature_names.extend(num_names)
    # 类别 OneHot 列名
    ohe_cat = pre.transformers_[1][1]
    cat_cols = list(pre.transformers_[1][2])
    cat_feature_names = list(ohe_cat.get_feature_names_out(cat_cols))
    feature_names.extend(cat_feature_names)

    # 线性模型贡献
    X_arr = x.toarray() if hasattr(x, "toarray") else x
    coefs = getattr(clf, "coef_", None)
    if coefs is None:
        return []
    contrib = (X_arr * coefs.ravel()).ravel()

    pairs = [
        {"feature": feature_names[i], "contrib": float(contrib[i])}
        for i in range(len(feature_names))
    ]
    pairs.sort(key=lambda d: abs(d["contrib"]), reverse=True)
    return pairs[:topk]


def _ensure_columns(df: pd.DataFrame, cols: List[str], kind: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"特征视图缺少{kind}列: {missing}。请检查 vw_employee_features 视图口径。")


# -----------------------------
# Public API
# -----------------------------
def score_employee(user_id: int, requester: User | None = None) -> ScoreResult:
    bundle, cols = _load_model_bundle()
    teacher = bundle["teacher"]
    student = bundle["student"]
    meta = bundle["meta"]

    SENSITIVE_COLS = cols["SENSITIVE_COLS"]
    NUM_COLS = cols["NUM_COLS"]
    CAT_COLS = cols["CAT_COLS"]

    # 1) 取一行特征（来自只读视图）
    fv = EmployeeFeatureView.objects.filter(user_id=user_id).values().first()
    if not fv:
        raise ValueError("未找到该员工的特征行（请检查 vw_employee_features 视图是否包含该用户）")

    df = pd.DataFrame([fv])

    # 列检查（避免训练/推理口径不一致）
    _ensure_columns(df, SENSITIVE_COLS, "敏感")
    _ensure_columns(df, NUM_COLS, "数值")
    _ensure_columns(df, CAT_COLS, "类别")

    # 简单空值保护：数值缺失→0，类别/敏感缺失→'NA'
    df[NUM_COLS] = df[NUM_COLS].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    for c in CAT_COLS + SENSITIVE_COLS:
        df[c] = df[c].astype(str).replace({"None": "NA", "nan": "NA"}).fillna("NA")

    # 2) 教师模型打分（含敏感）
    teacher_input = df[SENSITIVE_COLS + NUM_COLS + CAT_COLS]
    proba_vec = teacher.predict_proba(teacher_input)
    proba = float(proba_vec[:, 1])
    score = round(proba * 100.0, 1)
    risk = _band(score)

    # 3) 学生模型解释（仅非敏感）
    student_input = df[NUM_COLS + CAT_COLS]
    expl = _explain_student(student, student_input)

    # 4) 公平指标/版本
    fairness_meta = meta.get("metrics", {})
    version = f"{meta.get('constraint', 'dp')}@eps={meta.get('eps', 0.05)}"

    # 5) 审计入库
    ScoringAudit.objects.create(
        employee_id=user_id,
        requester=requester,
        model_version=version,
        used_sensitive=True,
        sensitive_snapshot={k: fv.get(k) for k in SENSITIVE_COLS},
        score=score,
        risk_band=risk,
        metrics=fairness_meta,
    )

    return ScoreResult(
        score=score,
        risk_band=risk,
        explanation=expl,
        fairness=fairness_meta,
        version=version,
    )
