# filename: workflow/views_misc.py
from django.db import connection
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    """
    轻量健康检查：
    - DB ping: SELECT 1
    - 可扩展：后续加入缓存/外部依赖探测
    """
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            row = cur.fetchone()
        ok = (row and row[0] == 1)
        return Response({"ok": bool(ok), "db": bool(ok)})
    except Exception as e:
        return Response({"ok": False, "db": False, "error": str(e)})
