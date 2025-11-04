from django.core.management.base import BaseCommand
from workflow.models_home import HomeWidget

class Command(BaseCommand):
    help = "Bootstrap HomeWidget examples with layout & data_source"

    def handle(self, *args, **options):
        defs = [
            dict(kind="hero", area="hero", sort=0, title="Welcome", subtitle="GovFlow Portal",
                 icon="SmileTwoTone", col_span=12, row_span=2, data_source="none"),
            dict(kind="kpi", area="kpi", sort=10, title="Open Requests",
                 icon="FolderOpenOutlined", col_span=4, row_span=1,
                 data_source="builtin.kpi_open_requests"),
            dict(kind="kpi", area="kpi", sort=20, title="Overdue",
                 icon="AlertOutlined", col_span=4, row_span=1,
                 data_source="builtin.kpi_overdue"),
            dict(kind="kpi", area="kpi", sort=30, title="Daily Submit Rate",
                 icon="AreaChartOutlined", col_span=4, row_span=1,
                 data_source="builtin.kpi_daily_submit_rate"),
            dict(kind="news", area="industry", sort=10, title="Industry News",
                 icon="ReadOutlined", col_span=6, row_span=2,
                 data_source="builtin.news", query_params={"limit": 5}),
            dict(kind="requests", area="company", sort=10, title="Recent Requests",
                 icon="IssuesCloseOutlined", col_span=6, row_span=2,
                 data_source="builtin.requests_recent", query_params={"limit": 5}),
            dict(kind="goals", area="goals", sort=10, title="Team Goals",
                 icon="CheckCircleTwoTone", col_span=12, row_span=2,
                 data_source="builtin.goals"),
        ]
        created = 0
        for d in defs:
            obj, ok = HomeWidget.objects.get_or_create(
                kind=d["kind"], area=d["area"], sort=d["sort"], defaults=d
            )
            if ok:
                created += 1
        self.stdout.write(self.style.SUCCESS(f"HomeWidgets created: {created}"))
