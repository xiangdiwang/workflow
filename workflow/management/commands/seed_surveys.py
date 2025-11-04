# workflow/management/commands/seed_surveys.py
from __future__ import annotations
from typing import List
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone

from workflow.models import Survey, SurveyQuestion, SurveyOption

User = get_user_model()


def has_field(model, name: str) -> bool:
    try:
        model._meta.get_field(name)
        return True
    except Exception:
        return False


class Command(BaseCommand):
    help = "Seed multiple demo Surveys with English content."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=10, help="How many surveys to create")
        parser.add_argument(
            "--aud-users",
            type=str,
            default="",
            help="Comma-separated usernames as audience; empty = public for all users",
        )
        parser.add_argument(
            "--creator",
            type=str,
            default="",
            help="Username to set as created_by; defaults to first superuser if field exists",
        )
        parser.add_argument(
            "--anonymous",
            action="store_true",
            help="Mark surveys as anonymous (is_anonymous=True)",
        )
        parser.add_argument(
            "--allow-multi",
            action="store_true",
            help="Allow multiple submissions per user",
        )

    def handle(self, *args, **opts):
        count: int = opts["count"]
        aud_usernames: List[str] = [x.strip() for x in opts["aud_users"].split(",") if x.strip()]
        creator_uname: str = opts["creator"]
        is_anonymous: bool = bool(opts["anonymous"])
        allow_multi: bool = bool(opts["allow_multi"])

        # Resolve creator
        creator = None
        if has_field(Survey, "created_by"):
            if creator_uname:
                creator = User.objects.filter(username=creator_uname).first()
                if not creator:
                    self.stderr.write(self.style.WARNING(f"[warn] creator '{creator_uname}' not found; will try superuser"))
            if creator is None:
                creator = User.objects.filter(is_superuser=True).order_by("id").first()
            if creator is None:
                self.stderr.write(self.style.WARNING("[warn] No superuser found; created_by will be left empty."))

        # Resolve audience users (optional)
        aud_users = []
        if aud_usernames:
            aud_users = list(User.objects.filter(username__in=aud_usernames))
            missing = set(aud_usernames) - set(u.username for u in aud_users)
            if missing:
                self.stderr.write(self.style.WARNING(f"[warn] audience users not found: {', '.join(sorted(missing))}"))

        created = 0
        for i in range(1, count + 1):
            title = f"Team Pulse Survey #{i:02d}"
            if Survey.objects.filter(title=title).exists():
                self.stdout.write(self.style.NOTICE(f"[skip] {title} already exists"))
                continue

            # Create survey
            s_kwargs = {
                "title": title,
                "description": "This is an auto-generated survey for internal testing.",
                "is_anonymous": is_anonymous if has_field(Survey, "is_anonymous") else False,
                "allow_multiple_submissions": allow_multi if has_field(Survey, "allow_multiple_submissions") else False,
            }
            if has_field(Survey, "pinned"):
                s_kwargs["pinned"] = False
            if has_field(Survey, "start_at"):
                s_kwargs["start_at"] = None  # active any time
            if has_field(Survey, "end_at"):
                s_kwargs["end_at"] = None
            if has_field(Survey, "created_by") and creator is not None:
                s_kwargs["created_by"] = creator

            s = Survey.objects.create(**s_kwargs)

            # Audience: if specified, set aud_users; else keep empty = public
            if aud_users and hasattr(s, "aud_users"):
                s.aud_users.set(aud_users)

            # ---------- Questions (covering multiple types) ----------
            # Q1 single
            q1 = SurveyQuestion.objects.create(
                survey=s, text="Preferred cuisine", type="single", required=True, order=1
            )
            SurveyOption.objects.bulk_create(
                [
                    SurveyOption(question=q1, text="Chinese", order=1),
                    SurveyOption(question=q1, text="Japanese", order=2),
                    SurveyOption(question=q1, text="Italian", order=3),
                    SurveyOption(question=q1, text="Mexican", order=4),
                ]
            )

            # Q2 multi
            q2 = SurveyQuestion.objects.create(
                survey=s, text="Which days work best for you?", type="multi", required=False, order=2
            )
            SurveyOption.objects.bulk_create(
                [
                    SurveyOption(question=q2, text="Monday", order=1),
                    SurveyOption(question=q2, text="Wednesday", order=2),
                    SurveyOption(question=q2, text="Friday", order=3),
                ]
            )

            # Q3 free text
            SurveyQuestion.objects.create(
                survey=s, text="Any dietary restrictions?", type="text", required=False, order=3
            )

            # Q4 number
            SurveyQuestion.objects.create(
                survey=s, text="How many attendees from your team?", type="number", required=False, order=4
            )

            # Q5 rating
            SurveyQuestion.objects.create(
                survey=s, text="Rate last quarter's team lunch", type="rating", required=False, order=5
            )

            created += 1
            self.stdout.write(self.style.SUCCESS(f"[ok] Created {title}"))

        self.stdout.write(self.style.SUCCESS(f"Done. Created {created} survey(s)."))
