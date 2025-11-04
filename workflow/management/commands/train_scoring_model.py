# coding: utf-8
import os
import json
import joblib
import pandas as pd
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError

from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.linear_model import LogisticRegression

DEFAULT_DATA = "data/employee_training.parquet"
DEFAULT_TARGET = "label"  # 如果你的目标列不是 label，请运行时用 --target 覆盖
MODEL_ENV = "SCORING_MODEL_PATH"

class Command(BaseCommand):
    help = "Train a baseline sklearn model and save to SCORING_MODEL_PATH."

    def add_arguments(self, parser):
        parser.add_argument("--data", default=DEFAULT_DATA, help="training data parquet path")
        parser.add_argument("--target", default=DEFAULT_TARGET, help="target column name")
        parser.add_argument("--out", default=None, help="override model output path (optional)")

    def handle(self, *args, **opts):
        data_path = Path(opts["data"])
        target = opts["target"]
        out_path = opts["out"] or os.environ.get(MODEL_ENV)

        if not data_path.exists():
            raise CommandError(f"Training data not found: {data_path}")

        if not out_path:
            raise CommandError(
                f"Model output path is not set. Either pass --out or set {MODEL_ENV}."
            )

        self.stdout.write(self.style.NOTICE(f"Loading data: {data_path}"))
        df = pd.read_parquet(data_path)

        if target not in df.columns:
            raise CommandError(f"Target column '{target}' not in data columns: {list(df.columns)}")

        y = df[target]
        X = df.drop(columns=[target])

        # 自动识别数值/类别列
        cat_cols = [c for c in X.columns if X[c].dtype == "object" or str(X[c].dtype).startswith("category")]
        num_cols = [c for c in X.columns if c not in cat_cols]

        # 也处理 bool 当作类别（可选）
        for c in X.columns:
            if X[c].dtype == "bool" and c not in cat_cols and c not in num_cols:
                cat_cols.append(c)

        self.stdout.write(self.style.NOTICE(f"Numerical: {num_cols}"))
        self.stdout.write(self.style.NOTICE(f"Categorical: {cat_cols}"))

        pre = ColumnTransformer(
            transformers=[
                ("num", StandardScaler(with_mean=False), num_cols),
                ("cat", OneHotEncoder(handle_unknown="ignore"), cat_cols),
            ],
            remainder="drop",
            sparse_threshold=0.3,
        )

        clf = LogisticRegression(max_iter=1000)
        pipe = Pipeline([("pre", pre), ("clf", clf)])

        self.stdout.write(self.style.NOTICE("Fitting model..."))
        pipe.fit(X, y)

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(pipe, out_path)

        self.stdout.write(self.style.SUCCESS(f"Model saved -> {out_path}"))

        # 额外：保存特征列清单，方便生成 payload
        meta = {
            "features": list(X.columns),
            "target": target,
        }
        meta_path = out_path.with_suffix(".json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        self.stdout.write(self.style.SUCCESS(f"Meta saved -> {meta_path}"))

