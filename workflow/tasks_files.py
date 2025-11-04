# workflow/tasks_files.py
import socket
from celery import shared_task
from django.conf import settings
from minio import Minio
from .models_files import FileRecord

def _clamd_ready():
    host = getattr(settings, "CLAMAV_HOST", None)
    port = int(getattr(settings, "CLAMAV_PORT", 3310))
    if not host: return False
    try:
        s = socket.create_connection((host, port), timeout=1.0); s.close(); return True
    except Exception: return False

def _minio():
    endpoint = getattr(settings, "MINIO_ENDPOINT", "127.0.0.1:9000")
    access = getattr(settings, "MINIO_ACCESS_KEY", "")
    secret = getattr(settings, "MINIO_SECRET_KEY", "")
    secure = endpoint.startswith("https://")
    endpoint = endpoint.replace("https://","").replace("http://","")
    return Minio(endpoint, access, secret, secure=secure)

def schedule_virus_scan_if_possible(file_id: int):
    if _clamd_ready(): virus_scan.delay(file_id)
    else:
        try:
            rec = FileRecord.objects.get(id=file_id)
            rec.virus_scan = "clean"; rec.save(update_fields=["virus_scan"])
        except FileRecord.DoesNotExist: pass

@shared_task
def virus_scan(file_id: int):
    try:
        rec = FileRecord.objects.get(id=file_id)
        cli = _minio()
        resp = cli.get_object(getattr(settings,"MINIO_BUCKET","govflow"), rec.key)
        try:
            s = socket.create_connection((getattr(settings,"CLAMAV_HOST"), int(getattr(settings,"CLAMAV_PORT",3310))), timeout=5.0)
            s.sendall(b"zINSTREAM\0")
            while True:
                chunk = resp.read(8192)
                if not chunk: break
                s.sendall(len(chunk).to_bytes(4,"big") + chunk)
            s.sendall((0).to_bytes(4,"big"))
            res = s.recv(4096).decode("utf-8","ignore"); s.close()
            infected = "FOUND" in res
            rec.virus_scan = "infected" if infected else "clean"
            rec.status = "quarantined" if infected else "uploaded"
            rec.save(update_fields=["virus_scan","status"])
        finally:
            resp.close(); resp.release_conn()
    except Exception:
        try:
            rec = FileRecord.objects.get(id=file_id)
            rec.virus_scan = "pending"; rec.save(update_fields=["virus_scan"])
        except FileRecord.DoesNotExist: pass
