# -*- coding: utf-8 -*-
import json
import time
import io
import os
import requests
import mimetypes
from typing import Any, Dict, List

from django.http import StreamingHttpResponse, QueryDict
from django.http.request import HttpRequest
from django.utils import timezone
from django.conf import settings

from rest_framework import mixins, viewsets, permissions, status, throttling
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models_ai import AiChatSession, AiMessage, AIFile
from . import services_ai as ai  # ✅ 统一走你项目里已验证的 ai.chat()

# ---------- 并发闸门/归属校验（存在即用，不存在则平滑降级） ----------
try:
    from workflow.utils.ai_guardrails import (
        user_ai_semaphore, assert_doc_access,
        GuardError, TooBusyError,
    )
except Exception:
    from contextlib import contextmanager
    class GuardError(Exception): ...
    class TooBusyError(Exception): ...
    @contextmanager
    def user_ai_semaphore(user_id: int, max_concurrent: int = 2, ttl: int = 60):
        yield
    def assert_doc_access(user, doc):
        return


# ---------- 编码修复 ----------
def _repair_mojibake(s: str) -> str:
    if not isinstance(s, str) or not s:
        return s
    suspicious = ("Ã", "Â", "æ", "è", "ç", "�")
    if not any(ch in s for ch in suspicious):
        return s
    try:
        b = s.encode("latin1", errors="strict")
        fixed = b.decode("utf-8", errors="strict")
        if any("\u4e00" <= ch <= "\u9fff" for ch in fixed):
            return fixed
    except Exception:
        pass
    return s


# ---------- 轻量文件文本抽取（TXT/DOCX/PDF） ----------
def _extract_text_from_raw(raw: bytes, name: str, ctype: str, hard_limit: int = 8000) -> str:
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()

    def _trim(t: str) -> str:
        if not t:
            return ""
        return t[:hard_limit] + ("\n\n... [truncated]" if len(t) > hard_limit else "")

    # 纯文本
    if ext in {"txt", "csv", "log"} or (ctype.startswith("text/") and ext not in {"pdf", "docx"}):
        for enc in ("utf-8", "latin1"):
            try:
                return _trim(raw.decode(enc, errors="strict" if enc == "utf-8" else "ignore"))
            except Exception:
                pass
        return ""

    # DOCX
    if ext == "docx" or "officedocument.wordprocessingml.document" in ctype:
        try:
            from docx import Document
            bio = io.BytesIO(raw)
            return _trim("\n".join((p.text or "") for p in Document(bio).paragraphs))
        except Exception:
            return ""

    # PDF（优先 pypdf → PyPDF2 → pdfminer）
    if ext == "pdf" or ctype == "application/pdf":
        bio = io.BytesIO(raw)
        try:
            from pypdf import PdfReader
            r = PdfReader(bio)
            return _trim("\n".join((p.extract_text() or "") for p in r.pages))
        except Exception:
            try:
                import PyPDF2
                bio.seek(0)
                r = PyPDF2.PdfReader(bio)
                return _trim("\n".join((p.extract_text() or "") for p in r.pages))
            except Exception:
                try:
                    from pdfminer.high_level import extract_text
                    bio.seek(0)
                    return _trim(extract_text(bio))
                except Exception:
                    return ""

    # 兜底
    try:
        return _trim(raw.decode("utf-8"))
    except Exception:
        return _trim(raw.decode("latin1", errors="ignore"))


def _read_file_text__robust(f, hard_limit: int = 8000) -> str:
    name = getattr(f, "name", "file")
    ctype = getattr(f, "content_type", "") or mimetypes.guess_type(name)[0] or ""
    try:
        pos = f.tell()
    except Exception:
        pos = None
    try:
        raw = f.read()
    finally:
        try:
            f.seek(pos if (pos is not None) else 0)
        except Exception:
            pass
    return _extract_text_from_raw(raw, name, ctype, hard_limit=hard_limit)


# ---------- OpenAI（chatgpt5.0/gpt-5）最小封装 ----------
def _openai_chat(messages, model=None, stream=False, temperature=0.2):
    base = (getattr(settings, "OPENAI_BASE_URL", None) or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    key = getattr(settings, "OPENAI_API_KEY", None) or os.getenv("OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("OPENAI_API_KEY not configured")
    payload = {
        "model": model or getattr(settings, "OPENAI_DEFAULT_MODEL", "gpt-5"),
        "messages": messages,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    if not stream:
        r = requests.post(f"{base}/chat/completions", json=payload, headers=headers, timeout=30)
        # 让前端看到原始错误体（401/404）
        try:
            data = r.json()
        except Exception:
            r.raise_for_status()  # 抛出 HTTPError
            data = {"error": f"OpenAI HTTP {r.status_code}", "text": r.text[:500]}
        if r.status_code >= 400:
            # 直接抛出，让外层统一走错误分支
            raise RuntimeError(json.dumps(data, ensure_ascii=False))
        return data

    # 流式
    payload["stream"] = True
    r = requests.post(f"{base}/chat/completions", json=payload, headers=headers, stream=True, timeout=30)

    def iterator():
        for line in r.iter_lines(decode_unicode=True):
            if not line:
                continue
            if line.startswith("data: "):
                datum = line[6:].strip()
                if datum == "[DONE]":
                    break
                try:
                    obj = json.loads(datum)
                except Exception:
                    continue
                # 让下游 _extract_delta_from_chunk 能读到 choices[0].delta.content
                yield obj

    return iterator()


# ======================== 文档问答 ========================
class DocAskView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [throttling.ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        doc_id = int(request.data.get("doc_id") or 0)
        question = (request.data.get("question") or "").strip()
        if not doc_id or not question:
            return Response({"detail": "doc_id/question required"}, status=400)

        try:
            u = AIFile.objects.get(pk=doc_id, owner=request.user)
        except AIFile.DoesNotExist:
            return Response({"detail": "document not found"}, status=404)

        try:
            assert_doc_access(request.user, u)
        except Exception:
            pass

        fobj = getattr(u, "file", None)
        if not fobj:
            return Response({"detail": "no file"}, status=500)

        name = getattr(u, "name", None) or getattr(fobj, "name", "") or "document"
        ctype = getattr(u, "content_type", "") or mimetypes.guess_type(name)[0] or ""
        with fobj.open("rb") as fp:
            raw = fp.read()

        content = _extract_text_from_raw(raw, name, ctype).strip()
        if not content:
            return Response({"reply": "I cannot extract text from this file."})

        messages = [
            {"role": "system", "content": f"You are a helpful assistant. A user uploaded a document `{name}`. Use ONLY the document content to answer."},
            {"role": "system", "content": f"[DOCUMENT CONTENT]\n{content}"},
            {"role": "user", "content": question},
        ]

        with user_ai_semaphore(request.user.id):
            try:
                answer = ai.chat(messages=messages, stream=False)
            except TypeError:
                answer = ai.chat(messages, stream=False)

        return Response({"reply": _repair_mojibake(answer), "attachments": [{"id": u.id, "name": name}]})


# ======================== 会话 / 消息 ========================
class IsOwner(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if isinstance(obj, AiChatSession):
            return obj.owner_id == request.user.id
        if isinstance(obj, AiMessage):
            return obj.session.owner_id == request.user.id
        return False


class AiChatSessionViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet
):
    """
    /api/ai/chat/sessions                  GET 列表 / POST 创建
    /api/ai/chat/sessions/<sid>            GET 详情 / DELETE 删除
    /api/ai/chat/sessions/<sid>/messages   POST 发消息（?stream=1 开流）
    """
    queryset = AiChatSession.objects.all()
    serializer_class = None
    permission_classes = [permissions.IsAuthenticated, IsOwner]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    # 仅对发消息动作节流；其它动作禁用节流（避免列表 429）
    def get_throttles(self):
        if getattr(self, "action", None) == "create_message":
            self.throttle_scope = "ai"
            self.throttle_classes = [throttling.ScopedRateThrottle]
            return super().get_throttles()
        return []

    def get_serializer_class(self):
        try:
            from .serializers_ai import AiChatSessionSer as AiChatSessionSerializer  # type: ignore
        except Exception:
            from .serializers_ai import AiChatSessionSerializer  # type: ignore
        return AiChatSessionSerializer

    def get_queryset(self):
        user = self.request.user
        try:
            return AiChatSession.objects.filter(owner=user).order_by("-updated_at", "-id")
        except Exception:
            return AiChatSession.objects.filter(owner=user).order_by("-last_message_at", "-id")

    def create(self, request, *args, **kwargs):
        data = request.data.copy()
        ser = self.get_serializer_class()(data=data)
        ser.is_valid(raise_exception=True)
        ser.save(owner=request.user)
        return Response(ser.data, status=201, content_type="application/json; charset=utf-8")

    @staticmethod
    def _extract_text(result: Any) -> str:
        if isinstance(result, dict):
            choices = result.get("choices") or [{}]
            output = result.get("output") or {}
            return (
                result.get("content")
                or result.get("text")
                or result.get("output_text")
                or output.get("text")
                or (choices[0].get("message") or {}).get("content")
                or (choices[0].get("delta") or {}).get("content")
                or ""
            )
        return (str(result) if result is not None else "")

    @staticmethod
    def _extract_delta_from_chunk(chunk: Any) -> str:
        if isinstance(chunk, dict):
            choices = chunk.get("choices") or [{}]
            output = chunk.get("output") or {}
            return (
                chunk.get("delta")
                or chunk.get("content")
                or chunk.get("text")
                or chunk.get("output_text")
                or output.get("text")
                or (choices[0].get("delta") or {}).get("content")
                or (choices[0].get("message") or {}).get("content")
                or ""
            )
        return (str(chunk) if chunk is not None else "")

    def retrieve(self, request, *args, **kwargs):
        resp = super().retrieve(request, *args, **kwargs)
        try:
            data = resp.data
            msgs = data.get("messages") or []
            for m in msgs:
                if "content" in m and isinstance(m["content"], str):
                    m["content"] = _repair_mojibake(m["content"])
                if "text" in m and isinstance(m["text"], str):
                    m["text"] = _repair_mojibake(m["text"])
        except Exception:
            pass
        resp["Content-Type"] = "application/json; charset=utf-8"
        return resp

    @action(detail=True, methods=["post"], url_path="messages")
    def create_message(self, request, pk=None):
        session = self.get_object()

        text = (request.data.get("content") or request.data.get("text") or "").strip()

        # 兼容 multipart: payload(json) 携带 content/provider/model
        if (not text) and request.content_type and "multipart/form-data" in request.content_type:
            payload_raw = request.data.get("payload")
            if payload_raw:
                try:
                    payload = json.loads(payload_raw)
                    text = (payload.get("content") or payload.get("text") or "").strip()
                    # 写回 provider/model（仅当 POST 表单里没有时）
                    if "provider" in payload and not request.data.get("provider"):
                        try:
                            request._request.POST = request._request.POST.copy()
                            request._request.POST["provider"] = payload.get("provider") or ""
                        except Exception:
                            pass
                    if "model" in payload and not request.data.get("model"):
                        try:
                            request._request.POST = request._request.POST.copy()
                            request._request.POST["model"] = payload.get("model") or ""
                        except Exception:
                            pass
                except Exception:
                    pass

        files_exist = bool(getattr(request, "FILES", None)) and (
            bool(request.FILES)
            or bool(request.FILES.get("file"))
            or bool(request.FILES.getlist("files"))
        )
        if not text:
            if files_exist:
                text = "(uploaded files)"
            else:
                return Response({"detail": "`content` (or `text`) is required"}, status=400)

        text = _repair_mojibake(text)

        # 附件提取（截断）
        attachments_texts: List[str] = []
        try:
            file_objs = []
            if hasattr(request, "FILES"):
                if request.FILES.getlist("files"):
                    file_objs.extend(request.FILES.getlist("files"))
                if request.FILES.get("file"):
                    file_objs.append(request.FILES.get("file"))
            for f in file_objs:
                name = getattr(f, "name", "file")
                txt = _read_file_text__robust(f, hard_limit=8000).strip()
                if txt:
                    attachments_texts.append(f"### Attachment: {name}\n{txt}")
        except Exception:
            pass

        # user 消息入库
        msg_fields = {f.name for f in AiMessage._meta.fields}
        msg_key = "content" if "content" in msg_fields else "text"
        user_msg = AiMessage.objects.create(session=session, role="user", **{msg_key: text})

        provider = request.data.get("provider") or getattr(session, "provider", None)
        model = request.data.get("model") or getattr(session, "model", None) or "qwen-plus"
        use_stream = (request.query_params.get("stream") == "1")

        # 组上下文
        msgs: List[Dict[str, str]] = []
        if getattr(session, "system_prompt", None):
            msgs.append({"role": "system", "content": session.system_prompt})
        for att in attachments_texts:
            msgs.append({"role": "system", "content": f"Attached file content (truncated):\n{att}"})
        for m in session.messages.all().order_by("created_at", "id"):
            msgs.append({"role": m.role, "content": getattr(m, msg_key)})

        def _touch_session(ts=None):
            try:
                AiChatSession.objects.filter(pk=session.pk).update(updated_at=ts or timezone.now())
            except Exception:
                AiChatSession.objects.filter(pk=session.pk).update(last_message_at=ts or timezone.now())

        def _save_final(assistant_text: str, token_in=None, token_out=None, latency_ms=None, error: str = ""):
            txt = assistant_text if (assistant_text and str(assistant_text).strip()) else "[no text from model]"
            txt = _repair_mojibake(txt)
            a = AiMessage.objects.create(
                session=session,
                role="assistant",
                **{msg_key: txt},
                token_in=token_in,
                token_out=token_out,
                latency_ms=latency_ms,
                error=error or "",
            )
            _touch_session(a.created_at)
            return a

        # 非流式
        if not use_stream:
            try:
                with user_ai_semaphore(request.user.id):
                    t0 = time.time()
                    try:
                        if (provider or "").lower() == "openai":
                            result = _openai_chat(messages=msgs, model=model, stream=False)
                        else:
                            try:
                                result = ai.chat(messages=msgs, model=model, provider=provider, stream=False)
                            except TypeError:
                                result = ai.chat(msgs, stream=False)
                    except Exception as e:
                        err_text = f"[backend error] {e}"
                        a = _save_final(err_text, error=str(e))
                        try:
                            from .serializers_ai import AiMessageSer as AiMessageSerializer  # type: ignore
                        except Exception:
                            from .serializers_ai import AiMessageSerializer  # type: ignore
                        return Response(
                            {"user": AiMessageSerializer(user_msg).data, "assistant": AiMessageSerializer(a).data},
                            status=201, content_type="application/json; charset=utf-8"
                        )

                    content = ""
                    usage = {}
                    try:
                        if isinstance(result, (dict, str)):
                            content = self._extract_text(result)
                            if isinstance(result, dict):
                                usage = (result.get("usage") or {})
                        elif hasattr(result, "__iter__") and not isinstance(result, (bytes, bytearray)):
                            collected = []
                            for chunk in result:
                                delta = self._extract_delta_from_chunk(chunk)
                                if delta:
                                    collected.append(delta)
                            content = "".join(collected)
                        else:
                            content = str(result or "")
                    except Exception as e:
                        content = f"[backend parse error] {e}"

                    latency_ms = int((time.time() - t0) * 1000)
                    a = _save_final(content,
                                    (usage or {}).get("prompt_tokens"),
                                    (usage or {}).get("completion_tokens"),
                                    latency_ms)
                    try:
                        from .serializers_ai import AiMessageSer as AiMessageSerializer  # type: ignore
                    except Exception:
                        from .serializers_ai import AiMessageSerializer  # type: ignore
                    return Response(
                        {"user": AiMessageSerializer(user_msg).data, "assistant": AiMessageSerializer(a).data},
                        status=201, content_type="application/json; charset=utf-8"
                    )
            except TooBusyError as e:
                return Response({"detail": str(e)}, status=429,
                                content_type="application/json; charset=utf-8")

        # 流式（SSE）
        def sse_gen():
            headers = "event: message\n"
            collected = []
            saved = False
            t0 = time.time()
            try:
                with user_ai_semaphore(request.user.id):
                    try:
                        if (provider or "").lower() == "openai":
                            iterator = _openai_chat(messages=msgs, model=model, stream=True)
                        else:
                            try:
                                iterator = ai.chat(messages=msgs, model=model, provider=provider, stream=True)
                            except TypeError:
                                iterator = ai.chat(msgs, stream=True)
                    except Exception as e:
                        err = f"[backend error] {e}"
                        yield headers + f"data: {json.dumps({'delta': err})}\n\n"
                        _save_final(err, error=str(e)); saved = True
                        yield "event: done\ndata: {}\n\n"; return

                    for chunk in iterator:
                        delta = self._extract_delta_from_chunk(chunk)
                        if delta:
                            collected.append(delta)
                            yield headers + f"data: {json.dumps({'delta': delta})}\n\n"
            except TooBusyError as e:
                err = f"[busy] {e}"
                yield headers + f"data: {json.dumps({'delta': err})}\n\n"
                _save_final(err, error=str(e)); saved = True
                yield "event: done\ndata: {}\n\n"
            except Exception as e:
                err = f"[backend error] {e}"
                yield headers + f"data: {json.dumps({'delta': err})}\n\n"
                _save_final(err, error=str(e)); saved = True
                yield "event: done\ndata: {}\n\n"
            finally:
                if not saved:
                    if collected:
                        latency_ms = int((time.time() - t0) * 1000)
                        _save_final("".join(collected), latency_ms=latency_ms)
                    else:
                        _save_final("[no text from model]")
                try:
                    yield "event: done\ndata: {}\n\n"
                except Exception:
                    pass

        resp = StreamingHttpResponse(sse_gen(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        resp["Connection"] = "keep-alive"
        return resp


# 兼容：/api/ai/sessions/<sid>/stream/
@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def ai_session_stream_alias(request, sid: int):
    try:
        AiChatSession.objects.get(pk=sid, owner=request.user)
    except AiChatSession.DoesNotExist:
        return Response({"detail": "session not found"}, status=404)

    try:
        if hasattr(request, "_request") and isinstance(request._request, HttpRequest):
            qd = request._request.GET.copy()
            qd["stream"] = "1"
            request._request.GET = qd
    except Exception:
        request.GET = QueryDict("stream=1", mutable=False)

    view = AiChatSessionViewSet.as_view({"post": "create_message"})
    return view(request, pk=sid)


# 兼容：/api/ai/sessions/<sid>/delete
@api_view(["DELETE", "POST"])
@permission_classes([permissions.IsAuthenticated])
def ai_session_delete_alias(request, sid: int):
    view = AiChatSessionViewSet.as_view({"delete": "destroy", "post": "destroy"})
    return view(request, pk=sid)
















