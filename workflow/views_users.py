# filename: workflow/views_users.py
from typing import List, Dict
from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

User = get_user_model()

def _full_name_of(u) -> str:
    fn = (getattr(u, "get_full_name", lambda: "")() or "").strip()
    if not fn:
        # 兼容 first_name/last_name 为空
        parts = [getattr(u, "first_name", "") or "", getattr(u, "last_name", "") or ""]
        fn = " ".join(p for p in parts if p).strip()
    return fn or getattr(u, "full_name", "") or u.username

def _avatar_url_of(u, request) -> str:
    """
    依次尝试:
    1) 字符串字段: u.avatar_url
    2) 文件字段:   u.avatar (ImageField/FileField)
    3) Profile:    u.profile.avatar
    成功后用 build_absolute_uri 拼成完整 URL。
    """
    # 1) 纯字符串字段
    url = (getattr(u, "avatar_url", "") or "").strip()
    if url:
        return request.build_absolute_uri(url) if not url.startswith(("http://", "https://")) else url

    # 2) 文件字段
    f = getattr(u, "avatar", None)
    if f and getattr(f, "url", None):
        return request.build_absolute_uri(f.url)

    # 3) Profile.avatar
    prof = getattr(u, "profile", None)
    if prof:
        pf = getattr(prof, "avatar", None)
        if pf and getattr(pf, "url", None):
            return request.build_absolute_uri(pf.url)

    # 4) 没有则返回空串（也可在此返回占位图）
    return ""

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_users(request):
    # 与前端约定使用 query（不是 q）
    q = (request.GET.get("query") or "").strip()
    if not q:
        return Response([])

    qs = (
        User.objects
        .filter(
            Q(username__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(email__icontains=q)
        )
        .order_by("username")[:20]
    )

    data: List[Dict] = []
    for u in qs:
        data.append({
            "id": u.id,
            "username": u.username,
            "full_name": _full_name_of(u),
            "avatar_url": _avatar_url_of(u, request),
        })
    return Response(data)

