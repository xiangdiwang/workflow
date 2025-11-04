# workflow/utils/ai_guardrails.py
from __future__ import annotations
import io, re, zipfile, contextlib, time
from typing import Tuple
from django.conf import settings
from django.core.exceptions import ValidationError, PermissionDenied
from django_redis import get_redis_connection

PDF_SIG = b"%PDF-"
ALLOWED_EXTS = {".pdf", ".docx", ".txt"}
ALLOWED_TYPES = {"pdf", "docx", "txt"}

class GuardError(ValidationError): ...
class TooBusyError(PermissionDenied): ...

def _sniff_type(f: io.BufferedIOBase, filename: str | None = None) -> str:
    pos = f.seek(0, 1)
    f.seek(0)
    head = f.read(8)
    f.seek(pos)
    name = (filename or "").lower()
    if head.startswith(PDF_SIG) or name.endswith(".pdf"):
        return "pdf"
    if name.endswith(".docx"):
        return "docx"
    if name.endswith(".txt"):
        return "txt"
    # fallback：简单文本判定
    try:
        # 小样本探测
        f.seek(0)
        sample = f.read(2048)
        f.seek(pos)
        sample.decode("utf-8")
        return "txt"
    except Exception:
        return "unknown"

def _pdf_page_count(raw: bytes) -> int:
    # 轻量页数统计（足够做上限判定）
    return len(re.findall(br"/Type\s*/Page\b", raw))

def _docx_para_count(fileobj: io.BufferedIOBase) -> int:
    pos = fileobj.tell()
    fileobj.seek(0)
    with zipfile.ZipFile(fileobj) as zf:
        with zf.open("word/document.xml") as docxml:
            xml = docxml.read()
    fileobj.seek(pos)
    return xml.count(b"<w:p")

def validate_upload(fileobj, filename: str) -> Tuple[str, int]:
    """返回 (ftype, size_bytes)，不合法抛 GuardError。"""
    # 尺寸
    fileobj.seek(0, 2)
    size = fileobj.tell()
    fileobj.seek(0)
    if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise GuardError({"file": f"File too large (> {settings.MAX_UPLOAD_MB}MB)"})

    ftype = _sniff_type(fileobj, filename)
    if ftype not in ALLOWED_TYPES:
        raise GuardError({"file": "Unsupported file type. Allowed: PDF/DOCX/TXT"})

    # 结构限制
    if ftype == "pdf":
        # 仅快速统计，避免全量解析
        raw = fileobj.read(min(size, 3_000_000))  # 只扫前 3MB
        pages = _pdf_page_count(raw)
        fileobj.seek(0)
        if pages > settings.MAX_PDF_PAGES:
            raise GuardError({"file": f"PDF pages exceed limit ({pages} > {settings.MAX_PDF_PAGES}). Try summary mode."})
    elif ftype == "docx":
        try:
            paras = _docx_para_count(fileobj)
            if paras > settings.MAX_DOCX_PARAS:
                raise GuardError({"file": f"DOCX paragraphs exceed limit ({paras} > {settings.MAX_DOCX_PARAS}). Try summary mode."})
        finally:
            fileobj.seek(0)
    else:
        # TXT：尝试 UTF-8 解码片段，避免二进制伪装
        try:
            chunk = fileobj.read(4096).decode("utf-8")
        except Exception:
            raise GuardError({"file": "TXT must be UTF-8 text"})
        finally:
            fileobj.seek(0)

    return ftype, size

@contextlib.contextmanager
def user_ai_semaphore(user_id: int, max_concurrent: int = 2, ttl: int = 60):
    """简单并发闸门：同一用户最多同时 N 个 AI 调用。"""
    r = get_redis_connection("default")
    key = f"ai:sem:{user_id}"
    cur = r.incr(key)
    try:
        if cur == 1:
            r.expire(key, ttl)
        if cur > max_concurrent:
            raise TooBusyError("Too many concurrent AI requests. Please wait.")
        yield
    finally:
        try:
            r.decr(key)
        except Exception:
            pass

def assert_doc_access(user, doc) -> None:
    """校验文档归属：同队/同项目/本人。字段名按你的模型调整。"""
    if getattr(doc, "owner_id", None) == user.id:
        return
    team_id = getattr(doc, "team_id", None)
    project_id = getattr(doc, "project_id", None)
    # 用户是否在文档团队成员里
    from workflow.models_collab import TeamMember, Project  # 按你的路径调整
    if team_id and TeamMember.objects.filter(team_id=team_id, user_id=user.id).exists():
        return
    if project_id and Project.objects.filter(id=project_id, team__teammember__user_id=user.id).exists():
        return
    raise PermissionDenied("You do not have access to this document.")
