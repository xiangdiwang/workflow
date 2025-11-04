# workflow/management/commands/bootstrap_workflow.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from river.models import Workflow, State, TransitionMeta, TransitionApprovalMeta
from workflow.models import Request

def S(name):
    return State.objects.get(label__iexact=name)

class Command(BaseCommand):
    help = "Bootstrap GovFlow river workflow: groups, users(optional), transitions & approvals."

    def add_arguments(self, parser):
        parser.add_argument("--create-users", action="store_true",
                            help="Create demo users (root, fin1, dept1) if they don't exist.")
        parser.add_argument("--keep-approved-reject", action="store_true",
                            help="Keep Approved->Rejected edge (default removes).")

    def handle(self, *args, **opts):
        ct = ContentType.objects.get_for_model(Request)
        wf = Workflow.objects.get(content_type=ct, field_name="status")

        # 0) 可选创建演示用户
        if opts["create_users"]:
            root, _ = User.objects.get_or_create(username="root", defaults={"is_staff": True, "is_superuser": True})
            fin1, _ = User.objects.get_or_create(username="fin1", defaults={"is_staff": True})
            dept1, _ = User.objects.get_or_create(username="dept1", defaults={"is_staff": True})
            self.stdout.write(self.style.SUCCESS(f"users ready: {[u.username for u in [root, fin1, dept1]]}"))

        # 1) 组
        g_submit, _ = Group.objects.get_or_create(name="submitter")
        g_dept, _   = Group.objects.get_or_create(name="dept_approver")
        g_fin,  _   = Group.objects.get_or_create(name="finance_approver")

        # 可选把演示用户加进组（若存在）
        for uname, grp in [("dept1", g_dept), ("fin1", g_fin)]:
            try:
                u = User.objects.get(username=uname)
                grp.user_set.add(u)
            except User.DoesNotExist:
                pass

        # 2) 状态（按你库里的真实 label，大小写忽略）
        s_draft     = S("draft")
        s_submitted = S("submitted")
        s_dept      = S("dept_approve")
        s_fin       = S("finance_approve")
        s_approved  = S("approved")
        try:
            s_rejected = S("rejected")
        except State.DoesNotExist:
            s_rejected = None

        def allow(src, dst, grp, priority=0):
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

        # 3) 授权：提交者、部门、财务、终审
        allow(s_draft,     s_submitted, g_submit, priority=0)
        allow(s_submitted, s_dept,      g_dept,   priority=0)
        allow(s_dept,      s_fin,       g_fin,    priority=0)
        allow(s_fin,       s_approved,  g_fin,    priority=0)

        # 4) 可选：中途拒绝
        if s_rejected:
            allow(s_dept, s_rejected, g_dept, priority=0)
            allow(s_fin,  s_rejected, g_fin,  priority=0)

        # 5) 默认移除 Approved -> Rejected（避免终态回退）
        if s_rejected and not opts.get("keep_approved_reject", False):
            try:
                tm = TransitionMeta.objects.get(workflow=wf, source_state=s_approved, destination_state=s_rejected)
                TransitionApprovalMeta.objects.filter(workflow=wf, transition_meta=tm).delete()
                tm.delete()
                self.stdout.write(self.style.WARNING("Removed Approved -> Rejected edge"))
            except TransitionMeta.DoesNotExist:
                pass

        self.stdout.write(self.style.SUCCESS("workflow bootstrap complete ✅"))
