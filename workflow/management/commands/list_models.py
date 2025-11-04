# coding: utf-8
from pathlib import Path
from datetime import datetime
import json
from django.core.management.base import BaseCommand

DEFAULT_BASE = Path("models/sweep_runs")

# 按优先级匹配的候选名（可按需要再加）
CANDIDATE_NAMES_ORDERED = [
    "teacher_fair.joblib",
    "student_explainer.joblib",
    "best_model.pkl",
    "model.pkl",
    "clf.pkl",
    "estimator.pkl",
    "model.joblib",
    "best.joblib",
    "model.sav",
    "model.bin",
]

CANDIDATE_SUFFIXES = {".joblib", ".pkl", ".sav", ".bin"}

def _find_model_file(exp_dir: Path) -> Path | None:
    # 1) 先按优先级在第一层找固定文件名
    for name in CANDIDATE_NAMES_ORDERED:
        f = exp_dir / name
        if f.exists() and f.is_file() and f.stat().st_size > 0:
            return f
    # 2) 常见子目录
    for sub in ["artifacts", "outputs", "checkpoints"]:
        for name in CANDIDATE_NAMES_ORDERED:
            f = exp_dir / sub / name
            if f.exists() and f.is_file() and f.stat().st_size > 0:
                return f
    # 3) 兜底：在该实验目录内最多向下1层，挑一个后缀匹配的文件
    for f in exp_dir.glob("*/*"):
        if f.is_file() and f.suffix.lower() in CANDIDATE_SUFFIXES and f.stat().st_size > 0:
            return f
    return None

class Command(BaseCommand):
    help = "List available experiment models under models/sweep_runs with basic info"

    def add_arguments(self, parser):
        parser.add_argument("--base", default=str(DEFAULT_BASE), help="sweep base directory")

    def handle(self, *args, **opts):
        base = Path(opts["base"]).resolve()
        if not base.exists():
            self.stdout.write(self.style.WARNING(f"Base directory not found: {base}"))
            return

        exps = [p for p in base.iterdir() if p.is_dir()]
        if not exps:
            self.stdout.write(self.style.WARNING(f"No experiments found under: {base}"))
            return

        self.stdout.write(f'{"exp":<63} | {"model_file":<24} | {"updated":<19} | metrics')
        self.stdout.write("-"*63 + "-+-" + "-"*24 + "-+-" + "-"*19 + "-+-" + "-"*7)

        for exp in sorted(exps, key=lambda p: p.stat().st_mtime, reverse=True):
            model_file = _find_model_file(exp)
            mtime = datetime.fromtimestamp(exp.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            model_name = model_file.name if model_file else "-"
            metrics = exp / "metrics.json"
            metrics_str = ""
            if metrics.exists():
                try:
                    mj = json.loads(metrics.read_text(encoding="utf-8"))
                    best_keys = [k for k in ["f1", "precision", "recall", "accuracy", "auc"] if k in mj]
                    if best_keys:
                        metrics_str = ", ".join(f"{k}={mj[k]}" for k in best_keys)
                except Exception:
                    pass
            self.stdout.write(f"{exp.name:<63} | {model_name:<24} | {mtime:<19} | {metrics_str}")
