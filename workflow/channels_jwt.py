# -*- coding: utf-8 -*-
# QueryString / Header 都支持的 SimpleJWT 中间件
from urllib.parse import parse_qs
from django.contrib.auth.models import AnonymousUser
from channels.db import database_sync_to_async
from rest_framework_simplejwt.authentication import JWTAuthentication

jwt = JWTAuthentication()

@database_sync_to_async
def _get_user(validated_token):
    # 用 SimpleJWT 自带的方法拿用户
    try:
        return jwt.get_user(validated_token)
    except Exception:
        return AnonymousUser()

def _pick_token_from_scope(scope) -> str | None:
    # 1) Authorization: Bearer <token>
    try:
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization")
        if auth:
            s = auth.decode()
            if s.lower().startswith("bearer "):
                return s.split(" ", 1)[1].strip()
    except Exception:
        pass
    # 2) ?token= / ?access= / ?access_token=
    try:
        q = parse_qs((scope.get("query_string") or b"").decode())
        return (q.get("token") or q.get("access") or q.get("access_token") or [None])[0]
    except Exception:
        return None

class SimpleJWTAuthMiddleware:
    """在 WebSocket 握手阶段用 JWT 验证用户，并写入 scope['user']。"""
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        user = AnonymousUser()
        tok = _pick_token_from_scope(scope)
        if tok:
            try:
                validated = jwt.get_validated_token(tok)
                user = await _get_user(validated)
            except Exception:
                user = AnonymousUser()
        scope["user"] = user
        return await self.inner(scope, receive, send)

# 兼容 “*MiddlewareStack” 的导出名（可在 asgi.py 里像 Stack 一样使用）
def JWTAuthMiddlewareStack(inner):
    return SimpleJWTAuthMiddleware(inner)

