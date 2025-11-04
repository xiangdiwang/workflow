from django.core.management.base import BaseCommand
from workflow.models_features import EmployeeFeaturesLatest
import pandas as pd, numpy as np, os

class Command(BaseCommand):
    help = "Export EmployeeFeaturesLatest to parquet with binary label by KPI quantile"

    def add_arguments(self, parser):
        parser.add_argument("--out", type=str, default="/app/data/employee_features.parquet")
        parser.add_argument("--quantile", type=float, default=0.70, help="KPI quantile threshold (0~1)")

    def handle(self, *args, **opts):
        out = opts["out"]; q = float(opts["quantile"])
        df = pd.DataFrame(list(EmployeeFeaturesLatest.objects.all().values()))
        if "kpi_score" not in df.columns:
            self.stderr.write("kpi_score missing; writing label_high_perf=0")
            df["label_high_perf"] = 0
        else:
            thr = float(df["kpi_score"].quantile(q))
            df["label_high_perf"] = (df["kpi_score"].fillna(0) >= thr).astype(int)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        df.to_parquet(out, index=False)
        zeros = int((df["label_high_perf"] == 0).sum())
        ones  = int((df["label_high_perf"] == 1).sum())
        self.stdout.write(self.style.SUCCESS(f"exported {len(df)} rows -> {out} ; label 0/1 = {zeros}/{ones} (q={q})"))
