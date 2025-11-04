# coding: utf-8
import os
import json
import pandas as pd
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError

DEFAULT_DATA = "data/employee_training.parquet"
DEFAULT_OUT = "tmp/sample_payload.json"

class Command(BaseCommand):
    help = "Create a sample JSON payload from the training data (one row)."

    def add_arguments(self, parser):
        parser.add_argument("--data", default=DEFAULT_DATA, help="training data parquet path")
        parser.add_argument("--target", default="label", help="target column name (to drop)")
        parser.add_argument("--out", default=DEFAULT_OUT, help="output json file")

    def handle(self, *args, **opts):
        data_path = Path(opts["data"])
        target = opts["target"]
        out_path = Path(opts["out"])
        out_path.parent.mkdir(parents=True, exist_ok=True)

        if not data_path.exists():
            raise CommandError(f"Data not found: {data_path}")

        df = pd.read_parquet(data_path)
        if target in df.columns:
            df = df.drop(columns=[target], errors="ignore")

        if df.empty:
            raise CommandError("Dataframe is empty; cannot make a sample payload.")

        sample = df.iloc[0].to_dict()

        # 统一生成常见的三种请求格式之一：instances
        payload = {"instances": [sample]}

        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        self.stdout.write(self.style.SUCCESS(f"Wrote sample payload -> {out_path}"))
        self.stdout.write(self.style.NOTICE("Payload root key: 'instances'"))
