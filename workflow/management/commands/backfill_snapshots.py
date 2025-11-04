# workflow/management/commands/backfill_snapshots.py
from __future__ import annotations

import random
from datetime import date, timedelta
from collections import defaultdict
from typing import Iterable, Tuple

from django.core.management.base import BaseCommand
from django.apps import apps
from django.db import transaction


def pick(model_name: str, **filters):
    M = apps.get_model("workflow", model_name)
    qs = M.objects.all()
    if filters:
        qs = qs.filter(**filters)
    if "name" in filters and not qs.exists():
        qs = M.objects.all()
    return qs.first()


def make_series(days: int, base_total: int) -> Iterable[Tuple[date, int, int, int, int]]:
    today = date.today()
    series = []
    done = random.randint(2, 5)
    doing = random.randint(1, 3)
    blocked = 0
    for i in range(days):
        d = today - timedelta(days=days - 1 - i)
        done += random.randint(0, 2)
        done = min(done, base_total - 2)
        todo = max(base_total - done - doing - blocked, 0)
        doing = max(min(doing + random.randint(-1, 2), 5), 0)
        blocked = max(min(blocked + random.choice([-1, 0, 0, 1]), 3), 0)
        series.append((d, todo, doing, done, blocked))
    return series


def set_field(obj, names, value) -> bool:
    for n in names:
        if hasattr(obj, n):
            setattr(obj, n, value)
            return True
    return False


def find_date_field(inst) -> str | None:
    for n in ["date", "day", "for_date", "snapshot_date", "ts", "created_at"]:
        if hasattr(inst, n):
            return n
    return None


def set_fk(kwargs_or_obj, Model, base: str, target) -> bool:
    """
    如果有 {base}_id 字段，就用 target.id；否则用 {base}。
    kwargs_or_obj 可以是 dict (get_or_create 过滤条件) 或 model instance。
    """
    id_name = f"{base}_id"
    if isinstance(kwargs_or_obj, dict):
        if hasattr(Model, id_name) and target is not None:
            kwargs_or_obj[id_name] = target.id
            return True
        if hasattr(Model, base) and target is not None:
            kwargs_or_obj[base] = target
            return True
    else:
        if hasattr(kwargs_or_obj, id_name) and target is not None:
            setattr(kwargs_or_obj, id_name, target.id)
            return True
        if hasattr(kwargs_or_obj, base) and target is not None:
            setattr(kwargs_or_obj, base, target)
            return True
    return False


class Command(BaseCommand):
    help = "Backfill project metric snapshots for demo (burndown/CFD)."

    def add_arguments(self, parser):
        parser.add_argument("--team", dest="team_name", default="Sprint Demo Team")
        parser.add_argument("--project", dest="project_name", default="Sprint 1")
        parser.add_argument("--days", type=int, default=14)
        parser.add_argument("--base-total", type=int, default=24)
        parser.add_argument(
            "--model",
            dest="model_path",
            help="Model path like workflow.ProjectMetricSnapshot",
        )
        parser.add_argument("--verbose", action="store_true")

    def handle(self, *args, **opts):
        team_name = opts["team_name"]
        project_name = opts["project_name"]
        days = opts["days"]
        base_total = opts["base_total"]
        model_path = opts.get("model_path")
        verbose = opts["verbose"]

        # 取 Team / Project
        Team = apps.get_model("workflow", "Team")
        Project = apps.get_model("workflow", "Project")
        team = pick("Team", name=team_name) or Team.objects.first()
        project = pick("Project", name=project_name) or Project.objects.first()
        if verbose:
            self.stdout.write(
                f"[info] team={getattr(team,'name',None)} project={getattr(project,'name',None)}"
            )

        # 快照模型
        if model_path:
            app_label, model_name = model_path.split(".", 1)
            Snapshot = apps.get_model(app_label, model_name)
        else:
            candidates = [
                ("workflow", "ProjectMetricSnapshot"),
                ("workflow", "DeptMetricsDaily"),
            ]
            Snapshot = None
            for app_label, model_name in candidates:
                try:
                    Snapshot = apps.get_model(app_label, model_name)
                    if verbose:
                        self.stdout.write(f"[info] snapshot model={Snapshot}")
                    break
                except Exception:
                    continue
            if not Snapshot:
                self.stdout.write("[warn] 未找到快照模型")
                return

        series = list(make_series(days, base_total))

        created = 0
        updated = 0
        with transaction.atomic():
            for d, todo, doing, done, blocked in series:
                probe = Snapshot()
                df = find_date_field(probe)
                if df:
                    setattr(probe, df, d)
                set_field(probe, ["todo", "to_do", "backlog", "open"], int(todo))
                set_field(probe, ["doing", "in_progress", "wip"], int(doing))
                set_field(probe, ["done", "closed", "completed"], int(done))
                set_field(probe, ["blocked", "blockers"], int(blocked))
                total = int(todo + doing + done + blocked)
                set_field(probe, ["total", "count", "items"], total)

                uniq = {}
                if df:
                    uniq[df] = d
                set_fk(uniq, Snapshot, "project", project)
                set_fk(uniq, Snapshot, "team", team)

                if uniq:
                    obj, is_created = Snapshot.objects.get_or_create(**uniq)
                    for fld in [
                        "todo",
                        "to_do",
                        "backlog",
                        "open",
                        "doing",
                        "in_progress",
                        "wip",
                        "done",
                        "closed",
                        "completed",
                        "blocked",
                        "blockers",
                        "total",
                        "count",
                        "items",
                    ]:
                        if hasattr(obj, fld) and hasattr(probe, fld):
                            setattr(obj, fld, getattr(probe, fld))
                    obj.save()
                    created += int(is_created)
                    updated += int(not is_created)
                else:
                    set_fk(probe, Snapshot, "project", project)
                    set_fk(probe, Snapshot, "team", team)
                    probe.save()
                    created += 1

        self.stdout.write(f"[ok] snapshots upserted: created={created}, updated={updated}")

        # 简单统计
        try:
            df_name = find_date_field(Snapshot())
            agg = defaultdict(int)
            if df_name:
                for row in Snapshot.objects.all():
                    d = getattr(row, df_name, None)
                    if d:
                        agg[str(d)] += 1
                self.stdout.write(f"[stat] snapshot rows by date: {dict(sorted(agg.items()))}")
        except Exception:
            pass

        self.stdout.write("[done] backfill finished.")

