from django.core.management.base import BaseCommand
from django.db import connection
import pandas as pd
from pathlib import Path

class Command(BaseCommand):
    help = "Export employee training dataset to Parquet/CSV from vw_employee_features + 历史标签"

    def add_arguments(self, parser):
        parser.add_argument("--out", default="data/employee_training.parquet")

    def handle(self, *args, **opts):
        out = Path(opts["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        # 读取特征视图
        with connection.cursor() as cur:
            cur.execute("SELECT * FROM vw_employee_features;")
            cols = [c[0] for c in cur.description]
            rows = cur.fetchall()
        df = pd.DataFrame(rows, columns=cols)

        # 生成标签：示例——最近一条 PerformanceReview 的 grade in (A,B) 记 1，否则 0
        # 你也可以换成：是否离职、是否晋升等
        q = """
        SELECT pr.profile_id, pr.grade
        FROM workflow_performancereview pr
        JOIN (
          SELECT profile_id, MAX(created_at) AS mx
          FROM workflow_performancereview
          GROUP BY profile_id
        ) t ON t.profile_id=pr.profile_id AND t.mx=pr.created_at
        """
        with connection.cursor() as cur:
            cur.execute(q)
            gcols = [c[0] for c in cur.description]
            grows = cur.fetchall()
        gdf = pd.DataFrame(grows, columns=gcols)
        gdf["label_high_perf"] = gdf["grade"].fillna("").isin(["A","a","A+","B"]).astype(int)

        # 合并：profile_id ↔ user_id 的映射（简化：取 EmployeeProfile.user_id）
        map_df = pd.read_sql("SELECT id AS profile_id, user_id FROM workflow_employeeprofile", connection)
        df = df.merge(map_df, on="user_id", how="left")
        df = df.merge(gdf[["profile_id","label_high_perf"]], on="profile_id", how="left")
        df["label_high_perf"] = df["label_high_perf"].fillna(0).astype(int)
        df = df.drop(columns=["profile_id"])

        if out.suffix == ".parquet":
            df.to_parquet(out, index=False)
        else:
            df.to_csv(out, index=False, encoding="utf-8-sig")

        self.stdout.write(self.style.SUCCESS(f"Exported {len(df)} rows -> {out}"))
