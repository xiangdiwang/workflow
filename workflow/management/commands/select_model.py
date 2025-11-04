# coding: utf-8
import shutil
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError

DEFAULT_BASE = Path("models/sweep_runs")
DEFAULT_ACTIVE = Path("models/model.pkl")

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
    for name in CANDIDATE_NAMES_ORDERED:
        f = exp_dir / name
        if f.exists() and f.is_file() and f.stat().st_size > 0:
            return f
    for sub in ["artifacts", "outputs", "checkpoints"]:
        for name in CANDIDATE_NAMES_ORDERED:
            f = exp_dir / sub / name
            if f.exists() and f.is_file() and f.stat().st_size > 0:
                return f
    for f in exp_dir.glob("*/*"):
        if f.is_file() and f.suffix.lower() in CANDIDATE_SUFFIXES and f.stat().st_size > 0:
            return f
    return None

class Command(BaseCommand):
    help = "Activate a sweep experiment model as models/model.pkl"

    def add_arguments(self, parser):
        parser.add_argument("exp_or_file", help="experiment name (e.g. run_018_...) OR path to a model file")
        parser.add_argument("--base", default=str(DEFAULT_BASE), help="sweep base directory")
        parser.add_argument("--out", default=str(DEFAULT_ACTIVE), help="active model path")
        parser.add_argument("--dry-run", action="store_true", help="show only")
        parser.add_argument("--prefer", choices=["auto", "teacher", "student", "any"], default="auto",
                            help="prefer a candidate when multiple are present")

    def handle(self, *args, **opts):
        exp_or_file = opts["exp_or_file"]
        base = Path(opts["base"]).resolve()
        out_path = Path(opts["out"]).resolve()
        prefer = opts["prefer"]

        src = Path(exp_or_file)
        if src.exists() and src.is_file() and (src.suffix.lower() in CANDIDATE_SUFFIXES):
            model_file = src
        else:
            exp_dir = (base / exp_or_file).resolve()
            if not exp_dir.exists():
                raise CommandError(f"Experiment directory not found: {exp_dir}")

            # 根据 prefer 简单调整优先级
            ordered = list(CANDIDATE_NAMES_ORDERED)
            if prefer == "teacher":
                ordered = ["teacher_fair.joblib"] + [n for n in ordered if n != "teacher_fair.joblib"]
            elif prefer == "student":
                ordered = ["student_explainer.joblib"] + [n for n in ordered if n != "student_explainer.joblib"]
            # prefer any/auto 就按默认

            # 复制一份 finder，按 ordered 顺序查找
            def find_with_order(ed: Path) -> Path | None:
                for name in ordered:
                    f = ed / name
                    if f.exists() and f.is_file() and f.stat().st_size > 0:
                        return f
                for sub in ["artifacts", "outputs", "checkpoints"]:
                    for name in ordered:
                        f = ed / sub / name
                        if f.exists() and f.is_file() and f.stat().st_size > 0:
                            return f
                for f in ed.glob("*/*"):
                    if f.is_file() and f.suffix.lower() in CANDIDATE_SUFFIXES and f.stat().st_size > 0:
                        return f
                return None

            model_file = find_with_order(exp_dir)
            if not model_file:
                raise CommandError(f"No model file found in {exp_dir}")

        if opts["dry_run"]:
            self.stdout.write(self.style.WARNING(f"[dry-run] Would copy {model_file} -> {out_path}"))
            return

        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(model_file, out_path)
        self.stdout.write(self.style.SUCCESS(f"Switched active model -> {out_path}"))
