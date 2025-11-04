from __future__ import annotations
from typing import Dict, Any, List, Optional
from datetime import timedelta, datetime
from urllib.parse import urljoin
import json, re

from django.conf import settings
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
tz = timezone
from django.shortcuts import get_object_or_404

from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response
from rest_framework import status
from django.views.decorators.cache import never_cache
from django.core.paginator import Paginator
from django.utils.text import slugify
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile

from .models_home import Topic, NewsSource, NewsItem, Goal, HomeWidget

try:
    from .models import Request
except Exception:
    Request = None  # type: ignore

# ---------- 小工具 ----------
def _has_field(model, name: str) -> bool:
    try:
        return any(getattr(f, 'name', None) == name for f in model._meta.get_fields())
    except Exception:
        return False

def _roles_of(user) -> List[str]:
    roles: List[str] = []
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        roles.append('Admin')
    try:
        if user.groups.filter(name__in=['Manager', 'Managers']).exists():
            roles.append('Manager')
        if user.groups.filter(name__in=['HR', 'Human Resources']).exists():
            roles.append('HR')
    except Exception:
        pass
    if not roles:
        roles.append('Staff')
    return roles

def _intersects(a, b) -> bool:
    return any(x in (b or []) for x in (a or []))

def _normalize_kind_area(kind: str, area: str):
    kind_alias = {'hero': 'hero_news', 'kpi': 'kpi_stat'}
    area_alias = {'hero': 'full', 'left': 'main'}
    return (kind_alias.get(kind or '', kind), area_alias.get(area or '', area))

def _abs_url(u: Optional[str], request) -> Optional[str]:
    if not u:
        return None
    s = str(u)
    if s.startswith('http://') or s.startswith('https://'):
        return s
    if s.startswith('/'):
        return request.build_absolute_uri(s)
    return request.build_absolute_uri(urljoin(settings.MEDIA_URL, s))

# 升级小图 → 高清图
def _upgrade_image_url(u: Optional[str]) -> Optional[str]:
    if not u:
        return u
    s = str(u)
    try:
        s = re.sub(r'(ichef\.bbci\.co\.uk/.*/standard/)\d+(/)', r'\g<1>976\2', s)
        s = re.sub(r'([?&])w=(\d+)', r'\g<1>w=1200', s)
        s = re.sub(r'/w_(\d+),', '/w_1200,', s)
    except Exception:
        pass
    return s

def _thumb_of(n: NewsItem) -> Optional[str]:
    for attr in ('image', 'image_url', 'cover', 'thumbnail_url'):
        v = getattr(n, attr, None)
        if v:
            if hasattr(v, 'url'):
                return v.url
            return str(v)
    tags = getattr(n, 'tags', {}) or {}
    for key in ('image', 'thumbnail', 'thumb', 'og:image'):
        v = tags.get(key)
        if v:
            if hasattr(v, 'url'):
                return v.url
            return str(v)
    return None

# ---------- News / HeroNews ----------
def _news_items_for_topic(topic_name_or_id, limit=5, request=None) -> List[Dict[str, Any]]:
    qs = NewsItem.objects.select_related('source', 'topic')
    if isinstance(topic_name_or_id, int):
        qs = qs.filter(topic_id=topic_name_or_id)
    elif topic_name_or_id:
        qs = qs.filter(Q(topic__name=topic_name_or_id))
    if _has_field(NewsItem, 'pinned'):
        qs = qs.order_by('-pinned', '-published_at', '-created_at')
    else:
        qs = qs.order_by('-published_at', '-created_at')
    out: List[Dict[str, Any]] = []
    for n in qs[:limit]:
        raw = _thumb_of(n)
        thumb = _abs_url(_upgrade_image_url(raw), request)
        out.append({
            'id': n.id,
            'title': n.title,
            'url': n.url,
            'summary': n.summary or '',
            'image': thumb,
            'source': getattr(n.source, 'name', '') or '',
            'topic': getattr(n.topic, 'name', None),
            'published_at': n.published_at,
            'created_at': n.created_at,
            'pinned': bool(getattr(n, 'pinned', False)) if _has_field(NewsItem, 'pinned') else False,
        })
    return out

def _hero_news(request=None) -> Dict[str, Any]:
    qs = NewsItem.objects
    if _has_field(NewsItem, 'pinned'):
        n = qs.filter(pinned=True).order_by('-published_at', '-created_at').first() or \
            qs.order_by('-published_at', '-created_at').first()
    else:
        n = qs.order_by('-published_at', '-created_at').first()
    if not n:
        return {'title': 'Welcome', 'url': '#', 'summary': 'No news yet', 'image': None}
    return {
        'title': n.title,
        'url': n.url,
        'summary': (n.summary or '')[:280],
        'image': _abs_url(_upgrade_image_url(_thumb_of(n)), request),
        'source': getattr(n.source, 'name', '') or '',
        'topic': getattr(n.topic, 'name', None),
        'published_at': n.published_at,
        'created_at': n.created_at,
        'pinned': bool(getattr(n, 'pinned', False)) if _has_field(NewsItem, 'pinned') else False,
    }

# ---------- KPI / 统计 ----------
def _week_bounds(now=None):
    """
    兼容 zoneinfo 的周起止计算
    """
    if now is None:
        now = tz.now()
    local_now = tz.localtime(now)
    weekday = local_now.weekday()  # Monday=0
    week_start_local = (local_now - timedelta(days=weekday)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    this_week_start = week_start_local
    next_week_start = this_week_start + timedelta(days=7)
    last_week_start = this_week_start - timedelta(days=7)
    return this_week_start, next_week_start, last_week_start

def _calc_daily_submit_rate():
    if Request is None:
        return 0.0
    now = timezone.now()
    this_week_start, next_week_start, last_week_start = _week_bounds(now)
    this_week_total = Request.objects.filter(created_at__gte=this_week_start, created_at__lt=next_week_start).count()
    last_week_total = Request.objects.filter(created_at__gte=last_week_start, created_at__lt=this_week_start).count()
    this_days = max(1, min((now - this_week_start).days + 1, 7))
    this_per_day = this_week_total / float(this_days)
    last_per_day = last_week_total / 7.0 if last_week_total > 0 else None
    rate = 1.0 if not last_per_day else max(0.0, min(1.0, this_per_day / last_per_day))
    return round(rate * 100.0, 1)

def _kpi_stat(user):
    now = timezone.now()
    open_cnt = Request.objects.filter(closed_at__isnull=True).count() if Request else 0
    overdue_cnt = Request.objects.filter(closed_at__isnull=True, due_at__lt=now).count() if Request else 0
    daily_submit_percent = _calc_daily_submit_rate()
    return {
        'items': [
            {'key': 'req_open', 'label': 'Open Requests', 'value': open_cnt},
            {'key': 'daily_submit_rate', 'label': 'Daily 提交率(本周)', 'value': daily_submit_percent, 'suffix': '%'},
            {'key': 'overdue', 'label': '逾期任务', 'value': overdue_cnt},
        ]
    }

def _mini_chart_requests_last_days(days=14):
    if Request is None:
        return {'series': [{'name': '新建请求', 'points': []}]}
    end = timezone.now().date()
    start = end - timedelta(days=days - 1)
    qs = (
        Request.objects.filter(created_at__date__gte=start, created_at__date__lte=end)
        .annotate(d=TruncDate('created_at'))
        .values('d').annotate(c=Count('id')).order_by('d')
    )
    by_day = {row['d'].isoformat(): row['c'] for row in qs}
    cur = start
    points = []
    while cur <= end:
        points.append([cur.isoformat(), int(by_day.get(cur.isoformat(), 0))])
        cur += timedelta(days=1)
    return {'series': [{'name': '新建请求', 'points': points}]}

def _goals_for_roles(roles, limit=10):
    qs = Goal.objects.all()
    qs = qs.order_by('-pinned', 'id') if _has_field(Goal, 'pinned') else qs.order_by('id')
    out = []
    for g in qs[:limit]:
        vis = list(getattr(g, 'visible_roles', []) or [])
        if vis and not _intersects(vis, roles):
            continue
        out.append({
            'id': g.id,
            'title': g.title,
            'owner': getattr(g, 'owner_name', '') or '',
            'due': g.due.isoformat() if getattr(g, 'due', None) else '',
            'progress': getattr(g, 'progress', 0),
        })
    return {'items': out}

def _recent_requests(limit=5):
    if Request is None:
        return {'items': []}
    qs = Request.objects.order_by('-created_at').values('id', 'title', 'status', 'created_at')[:limit]
    return {'items': list(qs)}

# ---------- 数据源解析 ----------
def ds_builtin_kpi_open_requests(widget, user):
    open_cnt = Request.objects.filter(closed_at__isnull=True).count() if Request else 0
    return {'value': open_cnt, 'unit': '', 'trend': None}

def ds_builtin_kpi_overdue(widget, user):
    now = timezone.now()
    overdue_cnt = Request.objects.filter(closed_at__isnull=True, due_at__lt=now).count() if Request else 0
    return {'value': overdue_cnt, 'unit': '', 'trend': None}

def ds_builtin_kpi_daily_submit_rate(widget, user):
    percent = _calc_daily_submit_rate()
    today = timezone.localdate()
    today_cnt = Request.objects.filter(created_at__date=today).count() if Request else 0
    return {'value': percent, 'unit': '%', 'trend': {'today': today_cnt}}

def ds_builtin_news(widget, user):
    qp = getattr(widget, 'query_params', {}) or {}
    limit = int(qp.get('limit', 5) or 5)
    topic = qp.get('topic') or (getattr(widget, 'config_json', {}) or {}).get('topic')
    return {'items': _news_items_for_topic(topic, limit, request=widget._request if hasattr(widget, '_request') else None)}

def ds_builtin_goals(widget, user):
    roles = _roles_of(user)
    qp = getattr(widget, 'query_params', {}) or {}
    limit = int(qp.get('limit', 10) or 10)
    return _goals_for_roles(roles, limit)

def ds_builtin_requests_recent(widget, user):
    qp = getattr(widget, 'query_params', {}) or {}
    limit = int(qp.get('limit', 5) or 5)
    return _recent_requests(limit)

def ds_custom_endpoint(widget, user):
    endpoint = (getattr(widget, 'query_params', {}) or {}).get('url')
    return {'endpoint': endpoint, 'items': []}

DATA_SOURCE_REGISTRY = {
    'builtin.kpi_open_requests': ds_builtin_kpi_open_requests,
    'builtin.kpi_overdue': ds_builtin_kpi_overdue,
    'builtin.kpi_daily_submit_rate': ds_builtin_kpi_daily_submit_rate,
    'builtin.news': ds_builtin_news,
    'builtin.goals': ds_builtin_goals,
    'builtin.requests_recent': ds_builtin_requests_recent,
    'custom.endpoint': ds_custom_endpoint,
    'none': lambda w, u: {'items': [], 'value': None},
}

# ---------- 空表引导（开发期） ----------
def _bootstrap_if_empty():
    if not settings.DEBUG:
        return
    try:
        if HomeWidget.objects.exists():
            return
    except Exception:
        return

    industry, _ = Topic.objects.get_or_create(name='Industry')
    company, _ = Topic.objects.get_or_create(name='Company')

    src_in, _ = NewsSource.objects.get_or_create(name='TechPulse', defaults={'kind': 'Manual', 'topic': industry})
    src_c, _ = NewsSource.objects.get_or_create(name='Internal', defaults={'kind': 'Manual', 'topic': company})

    NewsItem.objects.get_or_create(
        title='Cloud costs trending downward in APAC',
        url='https://example.com/cloud-costs',
        defaults={'source': src_in, 'topic': industry, 'summary': ''},
    )
    NewsItem.objects.get_or_create(
        title='Low-code platforms adoption in public sector',
        url='https://example.com/lowcode',
        defaults={'source': src_in, 'topic': industry, 'summary': ''},
    )
    NewsItem.objects.get_or_create(
        title='Q3 OKR: Service reliability hits 99.95%',
        url='https://example.com/okr',
        defaults={'source': src_c, 'topic': company, 'summary': 'Internal', **({'pinned': True} if _has_field(NewsItem, 'pinned') else {})},
    )

    Goal.objects.get_or_create(
        title='上线 Daily 审批最小闭环',
        defaults={'owner_name': 'Ops Team', 'progress': 60},
    )

    def new_hw(**kw):
        obj = HomeWidget()
        for k, v in kw.items():
            if _has_field(HomeWidget, k):
                setattr(obj, k, v)
        return obj

    items = []
    items.append(new_hw(kind='hero_news', area='full', sort=10, title='Company Highlight'))
    items.append(new_hw(kind='kpi_stat', area='right', sort=20, title='KPI Overview'))
    items.append(new_hw(kind='news_list', area='main', sort=30, title='Industry News'))
    items.append(new_hw(kind='news_list', area='main', sort=40, title='Company News'))
    items.append(new_hw(kind='goals', area='main', sort=50, title='Team Goals'))

    try:
        HomeWidget.objects.bulk_create(items)
    except Exception:
        for x in items:
            try:
                x.save()
            except Exception:
                pass

# ---------- 对外接口 ----------
@api_view(['GET'])
@permission_classes([IsAuthenticated])
@never_cache
def tiles(request):
    """
    返回:
    { 'widgets': [ { id, kind, area, sort, title, subtitle, icon, layout, config, data_source, data }, ... ] }
    """
    _bootstrap_if_empty()

    roles = _roles_of(request.user)
    widgets_out = []

    hw_qs = HomeWidget.objects.all()
    if _has_field(HomeWidget, 'enabled'):
        hw_qs = hw_qs.filter(enabled=True)

    for w in hw_qs.order_by('sort', 'id'):
        setattr(w, '_request', request)

        vis_roles = getattr(w, 'visible_roles', None)
        if vis_roles and not _intersects(vis_roles, roles):
            continue

        norm_kind, norm_area = _normalize_kind_area(getattr(w, 'kind', ''), getattr(w, 'area', 'main'))
        cfg = getattr(w, 'config_json', {}) or {}
        data_source = getattr(w, 'data_source', 'none') or 'none'

        resolver = DATA_SOURCE_REGISTRY.get(data_source, DATA_SOURCE_REGISTRY['none'])
        try:
            data = resolver(w, request.user)
        except Exception as e:
            data = {'error': str(e)}

        if (data_source or 'none') == 'none':
            if norm_kind == 'hero_news':
                data = _hero_news(request)
            elif norm_kind == 'news_list':
                topic = cfg.get('topic')
                limit = int(cfg.get('limit', 5))
                data = {'topic': topic or 'News', 'items': _news_items_for_topic(topic, limit, request)}
            elif norm_kind == 'kpi_stat':
                data = _kpi_stat(request.user)
            elif norm_kind == 'mini_chart':
                days = int(cfg.get('days', 14))
                data = _mini_chart_requests_last_days(days)
            elif norm_kind == 'goals':
                limit = int(cfg.get('limit', 10))
                data = _goals_for_roles(roles, limit)
            elif norm_kind == 'custom_html':
                data = {'html': cfg.get('html', '')}

        widgets_out.append({
            'id': getattr(w, 'id', 0),
            'kind': norm_kind,
            'area': norm_area,
            'sort': getattr(w, 'sort', 0),
            'title': getattr(w, 'title', '') or '',
            'subtitle': getattr(w, 'subtitle', '') or '',
            'icon': getattr(w, 'icon', '') or '',
            'layout': {
                'col_span': getattr(w, 'col_span', 12),
                'row_span': getattr(w, 'row_span', 1),
            },
            'config': cfg,
            'data_source': data_source,
            'data': data,
        })

    if not widgets_out:
        widgets_out = [{
            'id': 0,
            'kind': 'hero_news',
            'area': 'full',
            'sort': 10,
            'title': 'Welcome',
            'subtitle': '',
            'icon': '',
            'layout': {'col_span': 12, 'row_span': 2},
            'config': {},
            'data_source': 'none',
            'data': _hero_news(request),
        }]

    resp = Response({'widgets': widgets_out})
    resp['Cache-Control'] = 'no-store'
    return resp

# ✅ 新增：/api/home/widgets 兼容端点（前端现在请求这个）
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def widgets(request):
    """与 /api/home/tiles 等价；若 tiles 出错也返回空结构，避免 500。"""
    try:
        r = tiles(request)
        d = getattr(r, "data", {})
        if isinstance(d, dict) and "widgets" in d:
            return Response(d)
    except Exception:
        pass
    return Response({"widgets": []})

# ---------- 布局保存（仅管理员） ----------
@api_view(['POST'])
@permission_classes([IsAuthenticated, IsAdminUser])
def update_home_layout(request):
    """
    接收: [{id, area, sort, col_span, row_span}, ...]
    """
    body = request.data
    if not isinstance(body, list):
        return Response({'detail': 'Expect a list'}, status=status.HTTP_400_BAD_REQUEST)

    ids = [x.get('id') for x in body if isinstance(x, dict) and 'id' in x]
    mapping = {x['id']: x for x in body if isinstance(x, dict) and 'id' in x}
    qs = HomeWidget.objects.filter(id__in=ids)

    updated = 0
    for hw in qs:
        p = mapping.get(hw.id, {})
        if 'area' in p and _has_field(HomeWidget, 'area'): hw.area = p['area']
        if 'sort' in p and _has_field(HomeWidget, 'sort'): hw.sort = p['sort']
        if 'col_span' in p and _has_field(HomeWidget, 'col_span'): hw.col_span = p['col_span']
        if 'row_span' in p and _has_field(HomeWidget, 'row_span'): hw.row_span = p['row_span']
        hw.save()
        updated += 1
    return Response({'updated': updated})

# ---------- 置顶 / 取消置顶 ----------
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def news_pin(request, pk: int):
    item = get_object_or_404(NewsItem, pk=pk)
    if not item.pinned:
        item.pinned = True
        item.save(update_fields=['pinned'])
    return Response({'ok': True, 'id': item.id, 'pinned': item.pinned})

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def news_unpin(request, pk: int):
    item = get_object_or_404(NewsItem, pk=pk)
    if item.pinned:
        item.pinned = False
        item.save(update_fields=['pinned'])
    return Response({'ok': True, 'id': item.id, 'pinned': item.pinned})

# ---------- /api/news/topics ----------
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def news_topics(request):
    rows = []
    for t in Topic.objects.all().order_by('name'):
        s = getattr(t, 'slug', None) or (slugify(t.name) if getattr(t, 'name', None) else str(t.id))
        rows.append({'id': t.id, 'name': t.name, 'slug': s})
    return Response(rows)

# ---------- /api/news/items ----------
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def news_items(request):
    """
    支持筛选:
      - topic: 主题（可传 name 或 slug 或 id）
      - q: 关键词（title/summary 模糊匹配）
      - page, page_size: 分页
    返回 DRF 风格分页: {count, next, previous, results}
    """
    qs = NewsItem.objects.select_related('source', 'topic')

    topic = request.GET.get('topic') or ''
    if topic:
        if topic.isdigit():
            qs = qs.filter(topic_id=int(topic))
        else:
            qs = qs.filter(Q(topic__name=topic) | Q(topic__slug=topic))

    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(summary__icontains=q))

    try:
        qs.model._meta.get_field('pinned')
        qs = qs.order_by('-pinned', '-published_at', '-created_at')
    except Exception:
        qs = qs.order_by('-published_at', '-created_at')

    try:
        page_size = max(1, min(int(request.GET.get('page_size', 10)), 100))
    except Exception:
        page_size = 10
    try:
        page = max(1, int(request.GET.get('page', 1)))
    except Exception:
        page = 1

    paginator = Paginator(qs, page_size)
    page_obj = paginator.get_page(page)

    def build_url(p: Optional[int]):
        if p is None:
            return None
        params = request.GET.copy()
        params['page'] = str(p)
        params['page_size'] = str(page_size)
        return request.build_absolute_uri(request.path + '?' + params.urlencode())

    results = []
    for n in page_obj.object_list:
        t_slug = None
        if getattr(n, 'topic', None):
            t_slug = getattr(n.topic, 'slug', None) or (slugify(n.topic.name) if getattr(n.topic, 'name', None) else None)

        results.append({
            'id': n.id,
            'title': n.title,
            'url': n.url,
            'summary': n.summary or '',
            'published_at': n.published_at,
            'created_at': n.created_at,
            'image': _abs_url(_thumb_of(n), request),
            'source': {'id': n.source_id, 'name': getattr(n.source, 'name', '') if getattr(n, 'source', None) else ''},
            'topic': {'id': getattr(n.topic, 'id', None), 'name': getattr(n.topic, 'name', None), 'slug': t_slug} if getattr(n, 'topic', None) else None,
        })

    return Response({
        'count': paginator.count,
        'next': build_url(page + 1) if page_obj.has_next() else None,
        'previous': build_url(page - 1) if page_obj.has_previous() else None,
        'results': results,
    })

# ---------- Hero Intro ----------
def _get_or_create_hero_widget():
    w, _ = HomeWidget.objects.get_or_create(kind="hero_intro", defaults={})
    return w

def _get_store_holder():
    if _has_field(HomeWidget, "data"):
        return "data"
    if _has_field(HomeWidget, "config_json"):
        return "config_json"
    return None

def _load_hero_data(w):
    holder = _get_store_holder()
    if holder:
        return dict(getattr(w, holder, {}) or {}), holder
    return {}, None

def _save_hero_data(w, data, holder):
    if holder:
        setattr(w, holder, data)
        try:
            w.save(update_fields=[holder])
        except Exception:
            w.save()

def _abs_media_url(path: str) -> str:
    base = getattr(settings, "MEDIA_URL", "/media/")
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return urljoin(base, path.lstrip("/"))

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def hero_intro_get(request):
    w = _get_or_create_hero_widget()
    data, _holder = _load_hero_data(w)
    return Response({
        "title": data.get("title") or "Welcome",
        "summary": data.get("summary") or "",
        "button_text": data.get("button_text") or "Learn more",
        "button_url": data.get("button_url") or "",
        "image": _abs_url(data.get("image"), request),
        "source": data.get("source") or "",
    })

@api_view(["PUT","PATCH"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def hero_intro_set(request):
    user = request.user
    is_admin = user.is_superuser or getattr(user, "is_staff", False) \
               or user.groups.filter(name__in=["Manager","Managers"]).exists()
    if not is_admin:
        return Response({"detail": "Permission denied"}, status=403)

    w = _get_or_create_hero_widget()
    data, holder = _load_hero_data(w)

    for k in ["title","summary","button_text","button_url","source"]:
        v = request.data.get(k)
        if v is not None:
            data[k] = v

    image_file = request.FILES.get("image")
    if image_file:
        filename = default_storage.save(f"hero/{image_file.name}", ContentFile(image_file.read()))
        data["image"] = _abs_media_url(filename)

    _save_hero_data(w, data, holder)
    return Response(data)






