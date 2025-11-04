# workflow/management/commands/build_features_latest.py
from datetime import date
from typing import Dict, List
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Max, Avg, Count, Q

from workflow.models_profile import EmployeeStaticProfile
from workflow.models_timeseries import EmployeeDynamicSnapshot
from workflow.models_features import EmployeeFeaturesLatest, DeptMetricsDaily

class Command(BaseCommand):
    help = "Rebuild employee_features_latest and dept_metrics_daily"

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("Rebuilding employee_features_latest..."))
        n = self._rebuild_features_latest()
        self.stdout.write(self.style.SUCCESS(f"Upserted {n} rows into employee_features_latest."))

        self.stdout.write(self.style.WARNING("Recomputing dept_metrics_daily..."))
        m = self._rebuild_dept_metrics_daily()
        self.stdout.write(self.style.SUCCESS(f"Upserted {m} rows into dept_metrics_daily."))

    @transaction.atomic
    def _rebuild_features_latest(self) -> int:
        """
        将静态画像 + 30d 动态快照 + 派生特征 合并为“一人一行”，写入 EmployeeFeaturesLatest。
        - 去掉 N+1：一次性取出每个 user 的最新 30d 快照，放 dict。
        - 清表后 bulk_create（SQLite 下最稳）；若后续切 PG 可考虑 upsert。
        """
        # 1) 找出每个 user 的 30d 最新 end_at
        latest_30d = (
            EmployeeDynamicSnapshot.objects
            .filter(window="30d")
            .values("user_id")
            .annotate(end_at=Max("end_at"))
        )
        end_map: Dict[int, date] = {row["user_id"]: row["end_at"] for row in latest_30d}

        # 2) 一次性把“(user_id, end_at)”的快照取出来，放到 dict
        #    （避免对每个用户再发一条 SQL）
        pairs = [
            Q(user_id=uid, end_at=ea) for uid, ea in end_map.items() if ea is not None
        ]
        dyn_by_user: Dict[int, EmployeeDynamicSnapshot] = {}
        if pairs:
            q = pairs.pop()
            for cond in pairs:
                q |= cond
            for d in EmployeeDynamicSnapshot.objects.filter(window="30d").filter(q):
                dyn_by_user[d.user_id] = d  # 每个 user 只会命中唯一最新 end_at

        # 3) 取静态画像
        statics: List[EmployeeStaticProfile] = list(
            EmployeeStaticProfile.objects.select_related("user").all()
        )

        # 4) 清表 + 写入
        EmployeeFeaturesLatest.objects.all().delete()

        rows = []
        today = date.today()
        for s in statics:
            d = dyn_by_user.get(s.user_id)
            tenure_years = 0.0
            if s.hire_date:
                tenure_years = max(0.0, (today - s.hire_date).days / 365.25)
            edu_score = getattr(s, "education_quality_score", 1.0)

            rows.append(EmployeeFeaturesLatest(
                user_id=s.user_id,
                gender=s.gender, marital_status=s.marital_status, is_local=s.is_local,
                region=s.region, department=s.department, job_level=s.job_level,
                education_level=s.education_level, study_mode=s.study_mode,
                school_country=s.school_country, cn_tier=s.cn_tier, usnews_bucket=s.usnews_bucket,

                end_at=(d.end_at if d else None),
                kpi_score=(getattr(d, "kpi_score", None) if d else None),
                workload_hours=(getattr(d, "workload_hours", None) if d else None),
                response_min=(getattr(d, "response_min", None) if d else None),
                daily_count_30d=(getattr(d, "daily_count_30d", 0) if d else 0),
                trainings_90d=(getattr(d, "trainings_90d", 0) if d else 0),
                training_hours_90d=(getattr(d, "training_hours_90d", 0.0) if d else 0.0),
                tasks_completed_90d=(getattr(d, "tasks_completed_90d", 0) if d else 0),
                bugs_reported_90d=(getattr(d, "bugs_reported_90d", 0) if d else 0),
                customer_satisfaction=(getattr(d, "customer_satisfaction", None) if d else None),
                peer_review_score=(getattr(d, "peer_review_score", None) if d else None),
                team_collaboration_score=(getattr(d, "team_collaboration_score", None) if d else None),
                late_days_90d=(getattr(d, "late_days_90d", 0) if d else 0),
                sick_days_90d=(getattr(d, "sick_days_90d", 0) if d else 0),
                overtime_flag=(getattr(d, "overtime_flag", False) if d else False),
                has_daily_90d=(getattr(d, "has_daily_90d", False) if d else False),
                has_training_365d=(getattr(d, "has_training_365d", False) if d else False),

                tenure_years=tenure_years,
                education_quality_score=edu_score,
            ))

        EmployeeFeaturesLatest.objects.bulk_create(rows, batch_size=1000)
        return len(rows)

    @transaction.atomic
    def _rebuild_dept_metrics_daily(self) -> int:
        """按部门落一份当日聚合，供前端直接读。"""
        today = date.today()
        qs = (
            EmployeeFeaturesLatest.objects
            .values("department")
            .annotate(
                n=Count("user", distinct=True),            # ✅ 更严谨
                kpi_mean=Avg("kpi_score"),
                workload_mean=Avg("workload_hours"),
            )
        )
        written = 0
        for row in qs:
            DeptMetricsDaily.objects.update_or_create(
                dept=row["department"] or "Unknown",
                dt=today,
                defaults={"stats": {
                    "n": int(row["n"] or 0),
                    "kpi_mean": float(row["kpi_mean"] or 0.0),
                    "workload_mean": float(row["workload_mean"] or 0.0),
                }},
            )
            written += 1
        return written

