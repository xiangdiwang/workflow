# workflow/management/commands/init_river.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from river.models import Workflow, State, TransitionMeta, TransitionApprovalMeta
from workflow.models import Request

class Command(BaseCommand):
    help = "Init django-river approvals for Request.status"

    def handle(self, *args, **kwargs):
        ct = ContentType.objects.get_for_model(Request)
        wf = Workflow.objects.get(content_type=ct, field_name='status')

        g_dept, _ = Group.objects.get_or_create(name='dept_approver')
        g_fin,  _ = Group.objects.get_or_create(name='finance_approver')

        for uname, grp in [('root', g_dept), ('fin1', g_fin)]:
            try:
                u = User.objects.get(username=uname)
                grp.user_set.add(u)
            except User.DoesNotExist:
                self.stdout.write(self.style.WARNING(f"user {uname} not found"))

        def S(name): return State.objects.get(label__iexact=name)

        s_submitted     = S('submitted')
        s_dept_approve  = S('dept_approve')
        s_fin_approve   = S('finance_approve')
        s_approved      = S('approved')
        s_rejected      = S('rejected')  # 若无则注释相关两处

        def ensure_approval(src, dst, grp, priority=0):
            tm, _ = TransitionMeta.objects.get_or_create(
                workflow=wf, source_state=src, destination_state=dst
            )
            tam, created = TransitionApprovalMeta.objects.get_or_create(
                workflow=wf, transition_meta=tm, defaults={"priority": priority}
            )
            if not created and tam.priority is None:
                tam.priority = priority
                tam.save(update_fields=["priority"])
            tam.groups.add(grp)
            self.stdout.write(self.style.SUCCESS(f"{src.label} -> {dst.label} :: {grp.name}"))

        ensure_approval(s_submitted,    s_dept_approve, g_dept)
        ensure_approval(s_dept_approve, s_fin_approve,  g_fin)
        ensure_approval(s_fin_approve,  s_approved,     g_fin)
        ensure_approval(s_dept_approve, s_rejected,     g_dept)
        ensure_approval(s_fin_approve,  s_rejected,     g_fin)
