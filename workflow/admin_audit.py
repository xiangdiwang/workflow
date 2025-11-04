# filename: workflow/admin_audit.py
from django.contrib import admin
from .models_audit import ModelAudit

@admin.register(ModelAudit)
class ModelAuditAdmin(admin.ModelAdmin):
    list_display = ("model_version", "promoter", "created_at")
    search_fields = ("model_version", "promoter__username")
    ordering = ("-created_at",)
