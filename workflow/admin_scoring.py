# workflow/admin_scoring.py
from django.contrib import admin
from .model_io import get_current_model_status
from .models_scoring import ModelStatusProxy  # ← 用代理模型

@admin.register(ModelStatusProxy)
class ModelStatusAdmin(admin.ModelAdmin):
    change_list_template = "admin/workflow/modelstatus/change_list.html"
    list_display = ()
    actions = None

    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

    def get_queryset(self, request):
        # 借壳，不展示表数据；全靠模板
        return super().get_queryset(request).none()

    def changelist_view(self, request, extra_context=None):
        ctx = extra_context or {}
        ctx["status"] = get_current_model_status()
        return super().changelist_view(request, extra_context=ctx)
