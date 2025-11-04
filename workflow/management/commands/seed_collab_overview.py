from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
import random

from django.contrib.auth import get_user_model
from workflow.models_collab import Task, ProgressUpdate, Meeting, Team, Project

BLOCKERS_POOL = [
    "API rate limit",
    "Upstream dependency failure",
    "Waiting for approval",
    "Spec review pending",
    "External API change",
    "Test environment unstable",
    "Insufficient environment resources",
    "Security review pending",
]

MEETING_NOTES_POOL = [
    "Today: login state fixed; Next: write summary",
    "3 specs approved, 2 pending confirmation",
    "Risk: external API throttling; Mitigation: local cache",
    "Leftover issues tracked; ETA next Wed",
    "Build completed; preparing gray release",
]

class Command(BaseCommand):
    help = "Seed English demo data for project overview"

    def add_arguments(self, parser):
        parser.add_argument("--team", type=int, required=True)
        parser.add_argument("--project", type=int, required=True)
        parser.add_argument("--days", type=int, default=30)
        parser.add_argument("--updates", type=int, default=80)
        parser.add_argument("--meetings", type=int, default=8)

    def handle(self, *args, **opts):
        team_id = opts["team"]
        project_id = opts["project"]
        days = opts["days"]
        n_updates = opts["updates"]
        n_meetings = opts["meetings"]

        try:
            team = Team.objects.get(id=team_id)
            project = Project.objects.get(id=project_id, team=team)
        except Team.DoesNotExist:
            return self.stdout.write(self.style.ERROR("Team not found"))
        except Project.DoesNotExist:
            return self.stdout.write(self.style.ERROR("Project not found or not in team"))

        User = get_user_model()
        users = list(User.objects.all()[:5])
        if not users:
            return self.stdout.write(self.style.ERROR("No users to use as authors"))

        tasks = list(Task.objects.filter(project=project))
        if not tasks:
            return self.stdout.write(self.style.WARNING("No tasks in this project; nothing to seed"))

        now = timezone.now()
        # progress updates
        for _ in range(n_updates):
            t = random.choice(tasks)
            author = random.choice(users)
            created = now - timedelta(days=random.randint(0, max(1, days-1)), hours=random.randint(0, 23))
            percent = random.choice([0, 10, 20, 40, 60, 80, 100])
            has_blocker = random.random() < 0.45
            blockers = ""
            if has_blocker:
                picks = random.sample(BLOCKERS_POOL, k=random.choice([1,1,2]))
                blockers = "\n".join(picks)
            ProgressUpdate.objects.create(
                task=t, author=author, percent=percent,
                content=f"Progress updated to {percent}%.",
                blockers=blockers, created_at=created,
            )

        # meetings
        for _ in range(n_meetings):
            start = now - timedelta(days=random.randint(0, max(1, days-1)), hours=random.randint(0, 23))
            end = start + timedelta(hours=1)
            Meeting.objects.create(
                team=team, project=project, title="Weekly Sync",
                start_at=start, end_at=end,
                room_slug=f"team-{team.id}-seed-{random.randint(1000,9999)}",
                recorded=False, notes=random.choice(MEETING_NOTES_POOL),
            )

        return self.stdout.write(self.style.SUCCESS("Seeded English demo data."))
