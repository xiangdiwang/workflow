# filename: workflow/management/commands/show_model_meta.py
from django.core.management.base import BaseCommand, CommandError
from pathlib import Path
import joblib, json, os

class Command(BaseCommand):
    help = "Show info/meta of the currently active model"

    def handle(self, *args, **opts):
        model_path = Path("/app/models/model.pkl")
        if not model_path.exists():
            raise CommandError("No active model.pkl found under /app/models")

        # 尝试加载模型本身
        try:
            model = joblib.load(model_path)
            self.stdout.write(self.style.SUCCESS(f"Loaded model: {type(model)}"))
        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Failed to load model.pkl: {e}"))

        # 找 meta.joblib
        candidates = [
            Path("/app/models/current/meta.joblib"),
            Path("/app/models/scheme_d/meta.joblib"),
        ]
        # sweep_runs 下的 meta
        for p in Path("/app/models/sweep_runs").rglob("meta.joblib"):
            candidates.append(p)

        shown = False
        for meta_path in candidates:
            if meta_path.exists():
                try:
                    meta = joblib.load(meta_path)
                    self.stdout.write(self.style.HTTP_INFO(f"Meta found: {meta_path}"))
                    # 打印部分关键字段
                    if isinstance(meta, dict):
                        keys = list(meta.keys())
                        self.stdout.write(f"Meta keys: {keys}")
                        if "feature_columns" in meta:
                            self.stdout.write(f"Feature columns ({len(meta['feature_columns'])}):")
                            for col in meta["feature_columns"]:
                                self.stdout.write(f"  - {col}")
                        if "threshold" in meta:
                            self.stdout.write(f"Decision threshold: {meta['threshold']}")
                        if "params" in meta:
                            self.stdout.write(f"Training params: {json.dumps(meta['params'], indent=2)}")
                    shown = True
                    break
                except Exception as e:
                    self.stderr.write(self.style.ERROR(f"Failed to load {meta_path}: {e}"))

        if not shown:
            self.stdout.write("No meta.joblib found nearby.")
