# workflow/serializers_home.py
from urllib.parse import urljoin
from rest_framework import serializers
from django.conf import settings
from .models_home import NewsItem, Goal, HomeWidget, Topic, NewsSource  # noqa

def _abs_url(u: str | None, request) -> str | None:
    """
    把图片地址转成绝对 URL：
      - 已是 http(s) 直接返回
      - 以 / 开头：按站点根拼接
      - 其它：认为是 MEDIA 下的相对路径
    """
    if not u:
        return None
    s = str(u)
    if s.startswith('http://') or s.startswith('https://'):
        return s
    if s.startswith('/'):
        return request.build_absolute_uri(s)
    # 可能是 'news/xxx.jpg' 这类相对路径
    return request.build_absolute_uri(urljoin(settings.MEDIA_URL, s))

class TopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Topic
        fields = ["id", "name", "slug"]

class NewsSourceSerializer(serializers.ModelSerializer):
    topic = TopicSerializer(read_only=True)
    topic_id = serializers.PrimaryKeyRelatedField(
        source="topic", queryset=Topic.objects.all(), write_only=True, required=False
    )
    class Meta:
        model = NewsSource
        fields = ["id", "name", "kind", "enabled", "url", "topic", "topic_id"]

class NewsItemSerializer(serializers.ModelSerializer):
    source = NewsSourceSerializer(read_only=True)
    topic = TopicSerializer(read_only=True)
    image = serializers.SerializerMethodField()

    class Meta:
        model = NewsItem
        # 统一一个 Serializer，避免重复类名覆盖
        # link/ url 你的模型里只保留一种即可；这里以 url 为主，若没有可改成 link
        fields = [
            "id", "title", "url", "summary",
            "published_at", "created_at",
            "source", "topic",
            "image", "pinned", "tags",
        ]

    def get_image(self, obj: NewsItem):
        request = self.context.get("request")
        if not request:
            return None
        # 从 tags.thumbnail / obj.image / obj.image_url 三处兜底获取
        tags = getattr(obj, "tags", {}) or {}
        raw = tags.get("thumbnail") \
              or getattr(obj, "image_url", None) \
              or getattr(obj, "image", None)
        # ImageField 可能是 FieldFile；取 url
        if hasattr(raw, "url"):
            raw = raw.url
        return _abs_url(raw, request)
