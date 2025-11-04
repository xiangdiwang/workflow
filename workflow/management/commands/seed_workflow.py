# workflow/management/commands/seed_workflow.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group
from river.models import State, TransitionApprovalMeta, Workflow
from workflow.models import Request

class Command(BaseCommand):
    help = "Seed states, workflow and approvals for Request"

    def handle(self, *args, **options):
        # 1. 创建用户组
        dept_group, _ = Group.objects.get_or_create(name="DeptApprover")
        fin_group, _ = Group.objects.get_or_create(name="FinanceApprover")

        # 2. 创建状态
        draft, _ = State.objects.get_or_create(label="draft")
        dept_approve, _ = State.objects.get_or_create(label="dept_approve")
        finance_approve, _ = State.objects.get_or_create(label="finance_approve")
        approved, _ = State.objects.get_or_create(label="approved")
        rejected, _ = State.objects.get_or_create(label="rejected")

        # 3. 绑定 Workflow 到 Request.status
        wf, _ = Workflow.objects.get_or_create(
            content_type=Request._meta.get_field("status").content_type,
            field_name="status"
        )

        # 4. 定义状态转换 + 审批组
        TransitionApprovalMeta.objects.get_or_create(
            workflow=wf, source_state=draft, destination_state=dept_approve,
            priority=0, groups=[dept_group]
        )
        TransitionApprovalMeta.objects.get_or_create(
            workflow=wf, source_state=dept_approve, destination_state=finance_approve,
            priority=0, groups=[fin_group]
        )
        TransitionApprovalMeta.objects.get_or_create(
            workflow=wf, source_state=finance_approve, destination_state=approved,
            priority=0, groups=[fin_group]
        )
        TransitionApprovalMeta.objects.get_or_create(
            workflow=wf, source_state=dept_approve, destination_state=rejected,
            priority=0, groups=[dept_group]
        )
        TransitionApprovalMeta.objects.get_or_create(
            workflow=wf, source_state=finance_approve, destination_state=rejected,
            priority=0, groups=[fin_group]
        )

        self.stdout.write(self.style.SUCCESS("Seeded workflow successfully"))