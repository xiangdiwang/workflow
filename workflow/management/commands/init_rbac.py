from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from workflow.models import Request

class Command(BaseCommand):
    help = "Initialize RBAC groups and bind permissions"

    def handle(self, *args, **kwargs):
        ct = ContentType.objects.get_for_model(Request)

        # 自定义权限确保存在（也在 models.Meta 中声明了）
        want = {
            "can_assign_must_handler": "Can assign must handler",
            "can_approve": "Can approve/transition request",
            "can_view_all": "Can view all requests",
        }
        for codename, name in want.items():
            Permission.objects.get_or_create(codename=codename, name=name, content_type=ct)

        def p(code):
            return Permission.objects.get(codename=code, content_type=ct)

        perms = {
            "add_request": p("add_request"),
            "view_request": p("view_request"),
            "change_request": p("change_request"),
            "delete_request": p("delete_request"),
            "can_assign_must_handler": Permission.objects.get(codename="can_assign_must_handler", content_type=ct),
            "can_approve": Permission.objects.get(codename="can_approve", content_type=ct),
            "can_view_all": Permission.objects.get(codename="can_view_all", content_type=ct),
        }

        role_matrix = {
            "Admin":     ["add_request","view_request","change_request","delete_request","can_assign_must_handler","can_approve","can_view_all"],
            "Manager":   ["add_request","view_request","change_request","can_assign_must_handler","can_approve","can_view_all"],
            "Approver":  ["view_request","change_request","can_approve"],
            "Staff":     ["add_request","view_request"],
            "Applicant": ["add_request","view_request"],
        }

        for name, codes in role_matrix.items():
            g, _ = Group.objects.get_or_create(name=name)
            g.permissions.set([perms[c] for c in codes])
            g.save()
            self.stdout.write(self.style.SUCCESS(f"Synced group {name}"))
