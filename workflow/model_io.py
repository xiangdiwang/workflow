# filename: workflow/model_io.py
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, Optional

import joblib
from django.conf import settings

MODELS_DIR = Path(getattr(settings, "BASE_DIR", ".")) / "models" / "current"

def _safe_read_json(p: Path) -> Optional[Dict[str, Any]]:
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None

def _safe_joblib_load(p: Path) -> Optional[Dict[str, Any]]:
    if not p.exists():
        return None
    try:
        obj = joblib.load(p)
        # 你的 meta.joblib 通常是 dict：包含 AUC/F1/Precision/Recall/Confusion 等
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None

# workflow/model_io.py 里改 get_current_model_status()
def get_current_model_status() -> Dict[str, Any]:
    deployed = _safe_read_json(MODELS_DIR / "deployed.json") or {}
    meta = _safe_joblib_load(MODELS_DIR / "meta.joblib") or {}
    metrics_in_meta = meta.get("metrics", {}) if isinstance(meta.get("metrics"), dict) else {}

    def gi(*names):
        # 先顶层，再 metrics 子字典；大小写不敏感
        for n in names:
            for k, v in meta.items():
                if isinstance(k, str) and k.lower() == n.lower():
                    return v
            for k, v in metrics_in_meta.items():
                if isinstance(k, str) and k.lower() == n.lower():
                    return v
        return None

    metrics = {
        "AUC": gi("AUC","auc"),
        "F1": gi("F1","f1"),
        "Accuracy": gi("Accuracy","accuracy"),
        "Precision": gi("Precision","precision"),
        "Recall": gi("Recall","recall"),
        "DP_diff": gi("DP_diff","dp_diff"),
        "EO_diff": gi("EO_diff","eo_diff"),
        "threshold": gi("threshold","Threshold"),
        "n_train": gi("n_train","nTrain"),
        "n_test": gi("n_test","nTest"),
        "features_num": gi("features_num","featuresNum"),
        "features_cat": gi("features_cat","featuresCat"),
        "used_fair": gi("used_fair","usedFair"),
        "sensitive_cols": gi("sensitive_cols","sensitiveCols"),
        "min_group_size": gi("min_group_size","minGroupSize"),
        "rare_label": gi("rare_label","rareLabel"),
    }
    confusion = gi("Confusion","confusion")

    model_link = MODELS_DIR / "model.pkl"
    try:
        model_real = str(model_link.resolve()) if model_link.exists() else None
    except Exception:
        model_real = str(model_link) if model_link.exists() else None

    return {
        "ok": True,
        "model_symlink": str(model_link) if model_link.exists() else None,
        "model_realpath": model_real,
        "deployed": deployed,
        "metrics": metrics,
        "confusion": confusion,
        "raw_meta": meta,
    }

