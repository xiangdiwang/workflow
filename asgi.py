# -*- coding: utf-8 -*-
import os
import logging
from urllib.parse import parse_qs

from django.core.asgi import get_asgi_application
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth import get_user_model

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack

logger = logging.getLogger(__name__)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "govflow.settings")

# ---- HTTP 端（一定先能工作）----
django_asgi_app = get_asgi_application()


# ---- 轻量 JWT QueryString 中间件（?token=...）----
# 依赖 simplejwt，但如果没装/配置不当，也不会把整个 ASGI 弄崩。
def _decode_simplejwt(token: str):
    """
    返回 payload（dict）或 None
    """
    try:
        # 优先用官方 TokenBackend
        from rest_framework_simplejwt.backends import TokenBackend
        alg = settings.SIMPLE_JWT.get("ALGORITHM", "HS256")
        signing_key = settings.SIMPLE_JWT.get("SIGNING_KEY", settings.SECRET_KEY)
        verifying_key = settings.SIMPLE_JWT.get("VERIFYING_KEY", None)
        backend = TokenBackend(algorithm=alg, signing_key=signing_key, verifying_key=verifying_key)
        return backend.decode(token, verify=True)
    except Exception as e:
        logger.warning("WS token decode failed: %s", e)
        return None


class QueryStringJWTAuthMiddleware:
    """
    从 ws://.../?token=xxx 提取并验证 SimpleJWT，填充 scope['user']
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        user = AnonymousUser()
        try:
            raw_qs = (scope.get("query_string") or b"").decode("utf-8", "ignore")
            qs = parse_qs(raw_qs)
            token = (qs.get("token") or [None])[0]
            if token:
                payload = _decode_simplejwt(token)
                if payload and "user_id" in payload:
                    User = get_user_model()
                    u = User.objects.filter(id=payload["user_id"]).first()
                    if u:
                        user = u
        except Exception as e:
            logger.warning("QueryStringJWTAuthMiddleware error: %s", e)

        scope["user"] = user
        return await self.app(scope, receive, send)


# ---- 安全加载 websocket 路由，避免导入失败把 HTTP 也带崩 ----
def _load_ws_patterns():
    from importlib import import_module
    candidates = [
        "govflow.ws_routes",  # 如果 ws_routes.py 在 govflow 包里
        "ws_routes",          # 如果放在项目根目录
        "workflow.ws_routes"  # 兜底：若你把路由写在 app 里
    ]
    for mod in candidates:
        try:
            m = import_module(mod)
            patterns = getattr(m, "websocket_urlpatterns", None)
            if patterns:
                logger.info("Loaded websocket routes from %s", mod)
                return patterns
        except Exception as e:
            logger.warning("Import %s failed: %s", mod, e)
    logger.error("No websocket_urlpatterns found; WS will be disabled.")
    return []


websocket_urlpatterns = _load_ws_patterns()

# 只用 Auth + 我们的 QueryString JWT，中间**不做 Origin 校验**（开发环境最稳）
ws_app = URLRouter(websocket_urlpatterns)
ws_app = QueryStringJWTAuthMiddleware(ws_app)
ws_app = AuthMiddlewareStack(ws_app)

# ---- Protocol 路由 ----
application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": ws_app,
})









