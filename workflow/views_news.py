# workflow/views_news.py
from django.db.models import Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination

from .models_home import Topic, NewsSource, NewsItem
from .serializers_home import TopicSerializer, NewsSourceSerializer, NewsItemSerializer

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def news_topics(request):
    qs = Topic.objects.all().order_by("name")
    return Response(TopicSerializer(qs, many=True).data)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def news_sources(request):
    topic = request.query_params.get("topic")
    qs = NewsSource.objects.all()
    if topic:
        qs = qs.filter(topic__slug=topic) | qs.filter(topic__name__iexact=topic) | qs.filter(topic__id__iexact=topic)
    return Response(NewsSourceSerializer(qs.order_by("name"), many=True).data)

class _Paginator(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 100

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def news_items(request):
    topic = request.query_params.get("topic")
    q = request.query_params.get("q")
    pinned = request.query_params.get("pinned")
    qs = NewsItem.objects.select_related("source", "topic").order_by("-published_at", "-created_at")
    if topic:
        qs = qs.filter(Q(topic__slug=topic) | Q(topic__name__iexact=topic) | Q(topic__id__iexact=topic))
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(summary__icontains=q))
    if pinned is not None:
        val = str(pinned).lower() in ("1", "true", "yes")
        qs = qs.filter(pinned=val)

    paginator = _Paginator()
    page = paginator.paginate_queryset(qs, request)
    ser = NewsItemSerializer(page, many=True)
    return paginator.get_paginated_response(ser.data)
