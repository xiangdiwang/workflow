# workflow/ws_auth.py — tolerant SimpleJWT middleware for WebSocket
# - Parses JWT from querystring (?token= / ?access= / ?auth=) or Authorization: Bearer ... header
# - Validates with DRF SimpleJWT and sets scope['user']
# - NEVER raises during handshake; falls back to AnonymousUser on any error

from __future__ import annotations
import logging
from urllib.parse import parse_qs

from channels.auth import AuthMiddlewareStack
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser
from asgiref.sync import sync_to_async

try:
    from rest_framework_simplejwt.authentication import JWTAuthentication
except Exception:  # simplejwt not installed — keep middleware no-op
    JWTAuthentication = None  # type: ignore

logger = logging.getLogger(__name__)


async def _authenticate_raw_jwt(raw: str):
    if not JWTAuthentication:
        return None
    auth = JWTAuthentication()
    try:
        validated = await sync_to_async(auth.get_validated_token)(raw)
        user = await sync_to_async(auth.get_user)(validated)
        return user
    except Exception:
        logger.debug("JWT validation failed", exc_info=True)
        return None


class SimpleJWTQueryAuthMiddleware(BaseMiddleware):
    """Tolerant JWT auth for ASGI scope.

    Priority: querystring token > Authorization header > existing scope['user']
    Never raises; if token invalid/missing keeps AnonymousUser or session user.
    """

    async def __call__(self, scope, receive, send):
        try:
            if scope.get("type") == "websocket":
                # 1) query string
                raw_qs = scope.get("query_string") or b""
                q = parse_qs(raw_qs.decode("utf-8"), keep_blank_values=True)
                token = (
                    (q.get("token") or [None])[0]
                    or (q.get("access") or [None])[0]
                    or (q.get("auth") or [None])[0]
                )
                # 2) header: Authorization: Bearer xxx
                if not token:
                    headers = {k.decode(): v.decode() for k, v in (scope.get("headers") or [])}
                    authz = headers.get("authorization") or headers.get("Authorization")
                    if authz and authz.lower().startswith("bearer "):
                        token = authz.split(" ", 1)[1].strip()

                if token:
                    user = await _authenticate_raw_jwt(token)
                    if user is not None:
                        scope = dict(scope)
                        scope["user"] = user
        except Exception:
            # Swallow all errors to avoid 500 during handshake
            logger.exception("SimpleJWTQueryAuthMiddleware error")
            if "user" not in scope:
                scope = dict(scope)
                scope["user"] = AnonymousUser()

        return await super().__call__(scope, receive, send)


def JWTAuthMiddlewareStack(inner):
    # Keep session/cookie auth as well, then apply tolerant JWT parser
    return SimpleJWTQueryAuthMiddleware(AuthMiddlewareStack(inner))

