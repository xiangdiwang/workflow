# workflow/models_files.py
from django.db import models
from django.conf import settings

class FileRecord(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="files_owned")
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="files_received")
    project_id = models.IntegerField(null=True, blank=True)
    key = models.CharField(max_length=512, db_index=True)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=32, default="uploaded")          # uploaded / quarantined / deleted
    virus_scan = models.CharField(max_length=16, default="pending")        # pending / clean / infected
    created_at = models.DateTimeField(auto_now_add=True)

class FileAudit(models.Model):
    ACTIONS = (("upload_presign","upload_presign"),("commit","commit"),("download","download"),("blocked","blocked"))
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=32, choices=ACTIONS)
    file = models.ForeignKey(FileRecord, on_delete=models.SET_NULL, null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    ua = models.TextField(blank=True, default="")
    ts = models.DateTimeField(auto_now_add=True)
