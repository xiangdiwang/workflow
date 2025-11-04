# -*- coding: utf-8 -*-
import json
from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser

from .models_ai import AIFile
from .serializers_ai import AIFileSerializer
from . import services_ai as ai   # 适配层：OPENAI/ALIYUN/MOCK，非流式默认

class ChatView(APIView):
    """
    直连聊天（无会话持久化）
    前端：POST /api/chat/  或 /api/ai/chat/（我们都兼容）
    - JSON：{ messages: [{role, content}], stream?: false, provider?, model? }
    - multipart：payload(JSON) + files[*]
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        # 兼容 JSON 与 multipart(payload+files)
        if request.content_type and "multipart/form-data" in request.content_type:
            payload_raw = request.data.get("payload")
            try:
                payload = json.loads(payload_raw or "{}")
            except Exception:
                return Response({"detail": "Invalid payload"}, status=400)
            files = request.FILES.getlist("files")
        else:
            payload = request.data
            files = []

        messages = payload.get("messages") or []
        if not isinstance(messages, list):
            return Response({"detail": "messages must be a list"}, status=400)

        # 保存附件（供前端展示回显；也把文件名通过 system 提示给模型）
        saved = []
        for f in files:
            af = AIFile.objects.create(
                owner=request.user, file=f, name=f.name,
                mime=f.content_type or "", size=f.size or 0
            )
            saved.append(af)

        if saved:
            names = ", ".join(x.name for x in saved)
            messages = messages + [{
                "role": "system",
                "content": f"User attached files: {names}. If relevant, include analysis."
            }]

        # 调用模型（非流式）
        try:
            reply_text = ai.chat(messages)
        except Exception as e:
            reply_text = f"Error from AI provider: {e}"

        return Response({
            "reply": reply_text,
            "attachments": AIFileSerializer(saved, many=True).data
        })


class DocUploadView(APIView):
    """
    上传一个文件 → 返回 {id, name, url}
    前端：POST /api/doc/upload/ 或 /api/ai/doc/upload/
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        f = request.FILES.get("file")
        if not f:
            return Response({"detail": "file is required"}, status=400)
        af = AIFile.objects.create(
            owner=request.user, file=f, name=f.name,
            mime=f.content_type or "", size=f.size or 0
        )
        return Response({"id": af.id, "name": af.name, "url": af.url})


class DocAskView(APIView):
    """
    基于已上传文件做简单问答（目前仅传文件名上下文，后续可扩展为解析+RAG）
    前端：POST /api/doc/ask/ 或 /api/ai/doc/ask/
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        doc_id = request.data.get("doc_id")
        question = request.data.get("question") or ""
        if not doc_id:
            return Response({"detail": "doc_id is required"}, status=400)
        try:
            doc = AIFile.objects.get(id=doc_id)
        except AIFile.DoesNotExist:
            return Response({"detail": "doc not found"}, status=404)

        messages = [
            {"role": "system", "content": "You are a document assistant. Answer precisely and concisely."},
            {"role": "user",
             "content": f"File name: {doc.name}. Question: {question}. "
                        f"If you cannot access the file content, infer cautiously and say so."}
        ]
        try:
            reply = ai.chat(messages)
        except Exception as e:
            reply = f"Error from AI provider: {e}"
        return Response({"reply": reply})


class MeetingSummarizeView(APIView):
    """
    会议纪要生成（输入纯文本转写）
    前端：POST /api/meeting/summarize/ 或 /api/ai/meeting/summarize/
    body: { transcript: string, style?: 'bullets'|'full' }
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        transcript = request.data.get("transcript", "")
        style = request.data.get("style", "bullets")
        if not transcript:
            return Response({"detail": "transcript is required"}, status=400)

        # 直接用 services_ai.summarize（内部仍走 chat），非流式
        try:
            res = ai.summarize(transcript, style)
        except Exception as e:
            res = {"summary": f"Error from AI provider: {e}", "action_items": [], "risks": []}
        return Response(res)
