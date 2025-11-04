# workflow/views_files.py
import uuid
import logging
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from minio import Minio
from minio.error import S3Error

from .models_files import FileRecord, FileAudit
from .tasks_files import schedule_virus_scan_if_possible

log = logging.getLogger(__name__)

# ---------------- IP 获取 ----------------
def _fallback_client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")

try:
    from ipware import get_client_ip as _ipware_get_client_ip  # type: ignore

    def _get_client_ip(request):
        ip, _ = _ipware_get_client_ip(request)
        return ip or _fallback_client_ip(request)
except Exception:
    def _get_client_ip(request):
        return _fallback_client_ip(request)

# ---------------- MinIO 工具 ----------------
def _bucket() -> str:
    return getattr(settings, "MINIO_BUCKET", "govflow")

def _expire_td():
    return timedelta(seconds=int(getattr(settings, "PRESIGN_EXPIRE", 3600)))

def _region() -> str:
    # 显式提供 region，避免 SDK 在 presign 时探测 bucket location
    return getattr(settings, "MINIO_REGION", "us-east-1")

def _internal_minio() -> Minio:
    # 容器内访问 minio:9000
    endpoint = getattr(settings, "MINIO_ENDPOINT", "minio:9000")
    access = getattr(settings, "MINIO_ACCESS_KEY", "")
    secret = getattr(settings, "MINIO_SECRET_KEY", "")
    secure = endpoint.startswith("https://")
    endpoint = endpoint.replace("https://", "").replace("http://", "")
    return Minio(endpoint, access, secret, secure=secure)

def _public_minio_for_presign() -> Minio:
    """
    仅用于签名生成（不做真实 IO）。Host 必须与浏览器一致。
    在这里把 region 传入构造器，避免 presign 时发 /?location= 探测。
    """
    public = getattr(settings, "MINIO_PUBLIC_ENDPOINT", "http://localhost:9000")
    if not (public.startswith("http://") or public.startswith("https://")):
        public = "http://" + public
    u = urlparse(public)
    endpoint = (u.netloc or public).replace("https://", "").replace("http://", "")
    secure = u.scheme == "https"
    access = getattr(settings, "MINIO_ACCESS_KEY", "")
    secret = getattr(settings, "MINIO_SECRET_KEY", "")
    return Minio(endpoint, access, secret, secure=secure, region=_region())

# ---------------- 审计 ----------------
def _audit(request, action: str, file: FileRecord | None):
    ip = _get_client_ip(request)
    ua = request.META.get("HTTP_USER_AGENT", "")
    FileAudit.objects.create(
        user=request.user if request.user.is_authenticated else None,
        action=action,
        file=file,
        ip=ip,
        ua=ua,
    )

def _basename_from_key(key: str) -> str:
    part = key.rsplit("/", 1)[-1]
    return part.split("_", 1)[1] if "_" in part else part

# ---------------- 视图 ----------------
class PresignView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = request.data or {}
        filename = data.get("filename") or "upload.bin"
        key = f"uploads/{request.user.id}/{uuid.uuid4().hex}_{filename.replace('/', '_')}"
        try:
            # 容器内确保桶存在
            i_cli = _internal_minio()
            bucket = _bucket()
            try:
                if not i_cli.bucket_exists(bucket):
                    i_cli.make_bucket(bucket)
            except S3Error as e:
                log.warning("minio create bucket warning: %s", e)

            # 生成签名（region 只在构造器里设置，不在方法参数里传）
            p_cli = _public_minio_for_presign()
            upload_url = p_cli.presigned_put_object(bucket, key, expires=_expire_td())

            _audit(request, "upload_presign", None)
            return Response(
                {"upload_url": upload_url, "method": "PUT", "headers": {}, "key": key},
                status=200,
            )
        except Exception as e:
            log.exception("presign error: %s", e)
            return Response({"detail": f"minio error: {e.__class__.__name__}: {e}"}, status=502)

class CommitView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = request.data or {}
        key = data.get("key")
        if not key:
            return Response({"detail": "key required"}, status=400)

        rec = FileRecord.objects.create(
            owner=request.user,
            to_user_id=data.get("to_user"),
            project_id=data.get("project"),
            key=key,
            size=int(data.get("size") or 0),
            sha256=data.get("sha256") or "",
            status="uploaded",
            virus_scan="pending",
        )
        _audit(request, "commit", rec)
        schedule_virus_scan_if_possible(rec.id)
        return Response({"id": rec.id}, status=201)

class DownloadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, file_id: int):
        try:
            rec = FileRecord.objects.get(id=file_id)
        except FileRecord.DoesNotExist:
            return Response({"detail": "not found"}, status=404)

        if not (
            rec.owner_id == request.user.id
            or (rec.to_user_id and rec.to_user_id == request.user.id)
            or request.user.is_staff
        ):
            _audit(request, "blocked", rec)
            return Response({"detail": "forbidden"}, status=403)

        if rec.virus_scan == "infected":
            _audit(request, "blocked", rec)
            return Response({"detail": "file infected"}, status=403)

        try:
            p_cli = _public_minio_for_presign()
            url = p_cli.presigned_get_object(_bucket(), rec.key, expires=_expire_td())
            _audit(request, "download", rec)
            return Response({"url": url}, status=200)
        except Exception as e:
            log.exception("presigned_get error: %s", e)
            return Response({"detail": f"minio error: {e.__class__.__name__}: {e}"}, status=502)

class MyFilesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        kind = (request.GET.get("kind") or "sent").lower()
        limit = int(request.GET.get("limit") or 20)
        offset = int(request.GET.get("offset") or 0)

        qs = FileRecord.objects.all()
        if kind == "received":
            qs = qs.filter(to_user_id=request.user.id)
        else:
            qs = qs.filter(owner_id=request.user.id)

        total = qs.count()
        rows = []
        for r in qs.order_by("-created_at")[offset : offset + limit]:
            rows.append(
                {
                    "id": r.id,
                    "key": r.key,
                    "filename": _basename_from_key(r.key),
                    "size": r.size,
                    "status": r.status,
                    "virus_scan": r.virus_scan,
                    "created_at": r.created_at.isoformat(),
                    "owner": r.owner_id,
                    "to_user": r.to_user_id,
                    "project_id": r.project_id,
                }
            )

        next_offset = offset + limit if offset + limit < total else None
        return Response({"results": rows, "next_offset": next_offset, "total": total}, status=200)



