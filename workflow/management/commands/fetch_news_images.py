# workflow/management/commands/fetch_news_images.py
from django.core.management.base import BaseCommand

class Command(BaseCommand):
    help = "Backfill/refresh news images (placeholder)"

    def add_arguments(self, parser):
        parser.add_argument("--since-hours", type=int, default=72)

    def handle(self, *args, **opts):
        since_hours = opts["since_hours"]
        # TODO: 在这里填你的真实拉图逻辑；当前只是占位以避免 Celery 报错
        self.stdout.write(self.style.SUCCESS(f"[fetch_news_images] noop, since_hours={since_hours}"))
