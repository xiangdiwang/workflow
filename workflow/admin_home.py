# workflow/admin_home.py（新建）
from django.contrib import admin
from .models_home import Topic, NewsSource, NewsItem

@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("id","name","slug")
    search_fields = ("name","slug")

@admin.register(NewsSource)
class NewsSourceAdmin(admin.ModelAdmin):
    list_display = ("id","name","url","topic")
    list_filter = ("topic",)
    search_fields = ("name","url")

@admin.register(NewsItem)
class NewsItemAdmin(admin.ModelAdmin):
    list_display = ("id","title","topic","source","pinned","published_at","created_at")
    list_filter = ("topic","pinned","source")
    search_fields = ("title","summary")
    actions = ["make_pinned","make_unpinned"]

    @admin.action(description="Pin selected")
    def make_pinned(self, request, queryset):
        queryset.update(pinned=True)

    @admin.action(description="Unpin selected")
    def make_unpinned(self, request, queryset):
        queryset.update(pinned=False)
