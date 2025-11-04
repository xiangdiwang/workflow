# add-approved-reject.ps1
# Add transition approved -> rejected and bind it to FinanceApprover group.

New-Item -ItemType Directory -Force -Path scripts | Out-Null
$py = "scripts\add_approved_rejected.py"

$code = @"
from django.contrib.contenttypes.models import ContentType
from django.contrib.auth.models import Group
from river.models import Workflow, State, TransitionMeta, TransitionApprovalMeta
from workflow.models import Request

draft = State.objects.get(label="draft")
approved = State.objects.get(label="approved")
rejected = State.objects.get(label="rejected")

ct = ContentType.objects.get_for_model(Request)
wf, _ = Workflow.objects.get_or_create(content_type=ct, field_name="status", defaults={"initial_state": draft})
if wf.initial_state_id != draft.id:
    wf.initial_state = draft
    wf.save()

tm, _ = TransitionMeta.objects.get_or_create(workflow=wf, source_state=approved, destination_state=rejected)

fin = Group.objects.get_or_create(name="FinanceApprover")[0]
tam, _ = TransitionApprovalMeta.objects.get_or_create(workflow=wf, transition_meta=tm, defaults={"priority": 0})
tam.groups.clear()
tam.groups.add(fin)
tam.save()

print("OK: added approved->rejected bound to FinanceApprover")
"@

Set-Content -Path $py -Value $code -Encoding ASCII
python manage.py shell < $py
