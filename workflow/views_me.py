# workflow/views_me.py
from django.views.decorators.cache import never_cache
from django.contrib.auth import get_user_model
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework import status
import os

User = get_user_model()

# 尝试导入你现在用的静态档案模型；没有就忽略
try:
    from .models_profile import EmployeeStaticProfile
except Exception:
    EmployeeStaticProfile = None

# 向后兼容：如果还保留旧的 UserProfile
try:
    from .models import UserProfile
except Exception:
    UserProfile = None


def _pick_avatar_file(user):
    """
    返回 File 对象（若存在）：
    1) User.avatar
    2) user.employee_static_profile.avatar / user.employeestaticprofile.avatar
    3) user.profile.avatar（旧的）
    """
    # 1) User.avatar
    if hasattr(user, "avatar") and getattr(user, "avatar"):
        return user.avatar

    # 2) EmployeeStaticProfile
    for rel in ("employee_static_profile", "employeestaticprofile", "static_profile", "staticprofile"):
        p = getattr(user, rel, None)
        if p and hasattr(p, "avatar") and getattr(p, "avatar"):
            return p.avatar

    # 3) 旧的 profile
    p = getattr(user, "profile", None)
    if p and hasattr(p, "avatar") and getattr(p, "avatar"):
        return p.avatar

    return None


def _avatar_url_with_bust(user, request=None) -> str | None:
    """
    返回头像的绝对 URL；若没有就 None。
    自动附加 mtime 作为 ?t= 参数以避免缓存；同时检测物理文件是否存在。
    """
    f = _pick_avatar_file(user)
    if not f:
        return None

    # 物理存在性（避免 404）
    try:
        path = f.path
        if path and not os.path.exists(path):
            return None
    except Exception:
        pass

    try:
        url = f.url if hasattr(f, "url") else str(f)
    except Exception:
        return None

    # 绝对 URL
    if request is not None and not str(url).lower().startswith(("http://", "https://")):
        url = request.build_absolute_uri(url)

    # 加防缓存时间戳
    try:
        # 优先用存储后端的 mtime
        storage = getattr(f, "storage", None)
        name = getattr(f, "name", None)
        if storage and name:
            mtime = storage.get_modified_time(name)
            ts = int(mtime.timestamp())
        else:
            # 退化到文件系统
            ts = int(os.path.getmtime(f.path)) if hasattr(f, "path") else 0
        if ts:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}t={ts}"
    except Exception:
        pass

    return url


def _derive_roles_and_flags(u: User):
    gnames = set(u.groups.values_list("name", flat=True))
    roles = []
    if u.is_superuser:
        roles.append("Admin")
    for r in ("Admin", "Manager", "HR"):
        if r in gnames and r not in roles:
            roles.append(r)
    if not roles:
        roles = ["Staff"]

    is_admin = u.is_superuser or ("Admin" in gnames)
    is_manager = is_admin or ("Manager" in gnames)
    is_hr = is_admin or ("HR" in gnames)

    can_publish_survey = is_admin or is_hr or u.has_perm("workflow.add_survey") or u.has_perm("workflow.change_survey")
    can_approve_daily = is_admin or is_manager

    return roles, {
        "is_admin": bool(is_admin),
        "is_manager": bool(is_manager),
        "is_hr": bool(is_hr),
        "can_publish_survey": bool(can_publish_survey),
        "can_approve_daily": bool(can_approve_daily),
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@never_cache
def me(request):
    """
    当前登录用户信息。
    - 顶层：兼容旧结构（avatar_url / username 等）
    - 嵌套：推荐使用 user.avatar_url / user.display_name
    """
    u = request.user
    roles, flags = _derive_roles_and_flags(u)
    avatar = _avatar_url_with_bust(u, request)

    # 兼容/推荐同时返回
    data = {
        # 旧结构（兼容）
        "id": u.id,
        "username": u.username,
        "first_name": u.first_name,
        "last_name": u.last_name,
        "avatar_url": avatar,
        "groups": list(u.groups.values_list("name", flat=True)),
        "permissions_all": list(u.get_all_permissions()),
        # 新结构（推荐）
        "user": {
            "id": u.id,
            "username": u.username,
            "full_name": (f"{u.first_name} {u.last_name}".strip() or u.username),
            "display_name": (f"{u.first_name}{u.last_name}".strip() or u.username),
            "avatar_url": avatar,
        },
        "roles": roles,
        "permissions": flags,
    }
    resp = Response(data)
    resp["Cache-Control"] = "no-store"
    return resp


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def me_avatar(request):
    """
    上传并更新头像：字段名 avatar（png/jpg/jpeg/webp，<=5MB）
    保存优先顺序：EmployeeStaticProfile > User.avatar > UserProfile（旧）
    """
    file_obj = request.FILES.get("avatar")
    if not file_obj:
        return Response({"detail": "No file uploaded. Use form field 'avatar'."},
                        status=status.HTTP_400_BAD_REQUEST)

    if file_obj.size > 5 * 1024 * 1024:
        return Response({"detail": "File too large (max 5MB)."},
                        status=status.HTTP_400_BAD_REQUEST)

    allowed_ext = {"png", "jpg", "jpeg", "webp"}
    if not any(file_obj.name.lower().endswith("." + ext) for ext in allowed_ext):
        return Response({"detail": "Unsupported format. Use png/jpg/jpeg/webp."},
                        status=status.HTTP_400_BAD_REQUEST)

    u = request.user
    saved = False

    # 1) EmployeeStaticProfile（优先）
    if EmployeeStaticProfile is not None:
        prof, _ = EmployeeStaticProfile.objects.get_or_create(user=u)
        if hasattr(prof, "avatar"):
            prof.avatar = file_obj
            prof.save(update_fields=["avatar"])
            saved = True

    # 2) User.avatar
    if not saved and hasattr(u, "avatar"):
        u.avatar = file_obj
        u.save(update_fields=["avatar"])
        saved = True

    # 3) 旧的 UserProfile
    if not saved and UserProfile is not None:
        prof, _ = UserProfile.objects.get_or_create(user=u)
        if hasattr(prof, "avatar"):
            prof.avatar = file_obj
            prof.save(update_fields=["avatar"])
            saved = True

    if not saved:
        return Response({"detail": "No place to save avatar on server models."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return Response({"avatar_url": _avatar_url_with_bust(u, request)}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@never_cache
def users_lite(request):
    """
    轻量用户列表（带头像）
    """
    data = []
    for u in User.objects.all().order_by("id"):
        data.append({
            "id": u.id,
            "username": u.username,
            "first_name": u.first_name,
            "last_name": u.last_name,
            "avatar_url": _avatar_url_with_bust(u, request),
        })
    resp = Response(data)
    resp["Cache-Control"] = "no-store"
    return resp



