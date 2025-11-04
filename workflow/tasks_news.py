# workflow/tasks_news.py
"""
News collector (RSS/JSON) with image standardization + upsert (by url).
- 下载图片 → 尺寸校验 → 16:9 居中裁切 → 统一尺寸 → 存 MEDIA_ROOT/news/
- NewsItem 按 url 字段 update_or_create（旧文补图/更新，新文新增）
"""

from __future__ import annotations

import os
import re
import io
import json
import hashlib
import logging
from typing import Any, Dict, Iterable, Optional
from datetime import datetime, timedelta, timezone as dt_tz
from urllib.parse import urljoin
from collections import defaultdict

import requests
from PIL import Image
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

# 按你的项目路径导入模型
from .models_home import NewsSource, NewsItem

log = logging.getLogger(__name__)

# -----------------------
# 可调参数（可在 settings.py 覆写）
# -----------------------
IMG_MIN_W = getattr(settings, "NEWS_IMAGE_MIN_WIDTH", 600)
IMG_MIN_H = getattr(settings, "NEWS_IMAGE_MIN_HEIGHT", 340)
IMG_MAX_BYTES = getattr(settings, "NEWS_IMAGE_MAX_BYTES", 5 * 1024 * 1024)
IMG_TIMEOUT = getattr(settings, "NEWS_IMAGE_TIMEOUT", 8)

TARGET_W = getattr(settings, "NEWS_IMAGE_TARGET_WIDTH", 960)
TARGET_H = getattr(settings, "NEWS_IMAGE_TARGET_HEIGHT", 540)  # 16:9
OUT_FMT = getattr(settings, "NEWS_IMAGE_FORMAT", "JPEG").upper()  # 或 "WEBP"
OUT_QUALITY = int(getattr(settings, "NEWS_IMAGE_QUALITY", 85))
OUT_DIR = getattr(settings, "NEWS_IMAGE_DIR", "news")  # MEDIA_ROOT/news/

USER_AGENT = "govflow-newsbot/1.0 (+https://example.local)"
RSS_TIMEOUT = getattr(settings, "NEWS_RSS_TIMEOUT", 12)

# -----------------------
# 工具：下载 & 处理图片
# -----------------------
def _download_image(url: str) -> Optional[bytes]:
    try:
        headers = {"User-Agent": USER_AGENT}
        with requests.get(url, timeout=IMG_TIMEOUT, headers=headers, stream=True) as r:
            r.raise_for_status()
            content = r.content
            if len(content) > IMG_MAX_BYTES:
                log.info("drop image > max bytes: %s (%d bytes)", url, len(content))
                return None
            return content
    except Exception as e:
        log.debug("download image failed: %s (%s)", url, e)
        return None


def _center_crop_to_aspect(im: Image.Image, target_w: int, target_h: int) -> Image.Image:
    tr = target_w / target_h
    w, h = im.size
    if w <= 0 or h <= 0:
        return im
    r = w / h
    if abs(r - tr) < 1e-3:
        return im

    if r > tr:  # 太宽，裁左右
        new_w = int(h * tr)
        x1 = (w - new_w) // 2
        box = (x1, 0, x1 + new_w, h)
    else:  # 太窄，裁上下
        new_h = int(w / tr)
        y1 = (h - new_h) // 2
        box = (0, y1, w, y1 + new_h)
    return im.crop(box)


def _hash_name(src: str, ext: str) -> str:
    h = hashlib.sha1(src.encode("utf-8")).hexdigest()[:20]
    return f"{h}.{ext.lower()}"


def process_and_store_image(source_url: str) -> Optional[str]:
    """
    下载 → 校验最小尺寸 → 16:9 裁切 → 缩放统一尺寸 → 存储到 MEDIA_ROOT/news/
    返回可访问 URL（/media/news/xxx.jpg），失败返回 None
    """
    raw = _download_image(source_url)
    if not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        if w < IMG_MIN_W or h < IMG_MIN_H:
            log.info(
                "drop small image: %s (%dx%d < %dx%d)",
                source_url, w, h, IMG_MIN_W, IMG_MIN_H
            )
            return None

        out = _center_crop_to_aspect(im, TARGET_W, TARGET_H).resize(
            (TARGET_W, TARGET_H), Image.LANCZOS
        )

        buf = io.BytesIO()
        save_kwargs: Dict[str, Any] = {"quality": OUT_QUALITY, "optimize": True}
        if OUT_FMT == "WEBP":
            save_kwargs.update({"method": 6})
            ext = "webp"
        else:
            ext = "jpg"
        out.save(buf, OUT_FMT, **save_kwargs)
        buf.seek(0)

        filename = _hash_name(source_url, ext)
        rel_path = os.path.join(OUT_DIR, filename)

        if not default_storage.exists(rel_path):
            default_storage.save(rel_path, ContentFile(buf.read()))

        url = default_storage.url(rel_path)
        return url
    except Exception as e:
        log.debug("process image failed: %s (%s)", source_url, e)
        return None

# -----------------------
# 工具：解析时间/图片/RSS/JSON
# -----------------------
_IMG_TAG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.I)

def _parse_dt(v: Any) -> Optional[datetime]:
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=dt_tz.utc)
    # feedparser 的 published/updated
    try:
        import email.utils as eut
        if isinstance(v, str):
            ts = eut.parsedate_to_datetime(v)
            return ts if ts.tzinfo else ts.replace(tzinfo=dt_tz.utc)
    except Exception:
        pass
    # 常见 ISO 字符串
    try:
        from dateutil import parser as dup
        dt = dup.parse(str(v))
        return dt if dt.tzinfo else dt.replace(tzinfo=dt_tz.utc)
    except Exception:
        return None


def _first_image_from_entry(entry: Dict[str, Any], base_url: str = "") -> Optional[str]:
    # 1) media_content / media_thumbnail
    for key in ("media_content", "media_thumbnail"):
        arr = entry.get(key)
        if isinstance(arr, (list, tuple)) and arr:
            url = arr[0].get("url") if isinstance(arr[0], dict) else None
            if url:
                return urljoin(base_url, url)

    # 2) enclosure
    links = entry.get("links") or entry.get("link")  # link 也可能是 list
    if isinstance(links, list):
        for lk in links:
            if isinstance(lk, dict):
                if lk.get("rel") == "enclosure" and str(lk.get("type", "")).startswith("image/"):
                    if lk.get("href"):
                        return urljoin(base_url, lk["href"])

    # 3) content:encoded / summary / description 里的 <img>
    for key in ("content", "content:encoded", "summary", "description"):
        val = entry.get(key)
        if isinstance(val, list) and val and isinstance(val[0], dict):
            val = val[0].get("value")
        if isinstance(val, str):
            m = _IMG_TAG_RE.search(val)
            if m:
                return urljoin(base_url, m.group(1))

    # 4) image / thumbnail / picture 字段
    for key in ("image", "thumbnail", "picture"):
        v = entry.get(key)
        if isinstance(v, str):
            return urljoin(base_url, v)
        if isinstance(v, dict) and v.get("url"):
            return urljoin(base_url, v["url"])

    return None


def _iter_rss_items(src: NewsSource) -> Iterable[Dict[str, Any]]:
    """读取 RSS 源，yield 通用结构的 item"""
    try:
        import feedparser  # pip install feedparser
    except ImportError:
        raise RuntimeError("feedparser not installed. pip install feedparser")

    feed = feedparser.parse(src.url, request_headers={"User-Agent": USER_AGENT})
    base = feed.get("href") or src.url

    for e in feed.entries or []:
        yield {
            "title": e.get("title"),
            "summary": e.get("summary") or e.get("description"),
            "url": e.get("link"),  # ← 统一用 url 键返回
            "published_at": _parse_dt(e.get("published") or e.get("updated") or e.get("pubDate")),
            "image_url": _first_image_from_entry(e, base_url=base),
        }


def _iter_json_items(src: NewsSource) -> Iterable[Dict[str, Any]]:
    """
    读取 JSON 源，兼容常见结构：
    - { items: [...] } / { articles: [...] } / { data: [...] } / 直接是 list
    item 常见字段：title, summary/description, url/link, image/image_url/thumbnail, published/published_at
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    r = requests.get(src.url, timeout=RSS_TIMEOUT, headers=headers)
    r.raise_for_status()
    try:
        obj = r.json()
    except json.JSONDecodeError:
        log.warning("json parse failed for %s", src.url)
        return []

    if isinstance(obj, dict):
        for key in ("items", "articles", "data", "results"):
            if isinstance(obj.get(key), list):
                arr = obj[key]
                break
        else:
            arr = []
    elif isinstance(obj, list):
        arr = obj
    else:
        arr = []

    for it in arr:
        if not isinstance(it, dict):
            continue
        title = it.get("title") or it.get("headline") or it.get("name")
        url_val = it.get("url") or it.get("link")           # ← 归一到 url
        summary = it.get("summary") or it.get("description")
        published = it.get("published_at") or it.get("published") or it.get("date")

        # image candidates
        img = (
            it.get("image_url")
            or it.get("image")
            or it.get("thumbnail")
            or (isinstance(it.get("media"), dict) and it["media"].get("url"))
        )

        yield {
            "title": title,
            "summary": summary,
            "url": url_val,             # ← 统一用 url 键返回
            "published_at": _parse_dt(published),
            "image_url": img,
        }


def _iter_source_items(src: NewsSource) -> Iterable[Dict[str, Any]]:
    """根据 NewsSource 类型判断解析逻辑；兼容 kind/format/type 三种字段"""
    kind = (
        getattr(src, "kind", None)
        or getattr(src, "format", None)
        or getattr(src, "type", None)
        or "rss"
    )
    kind = str(kind).lower()
    if kind in ("rss", "atom", "feed"):
        return _iter_rss_items(src)
    if kind in ("json",):
        return _iter_json_items(src)
    # 默认按 RSS 处理
    return _iter_rss_items(src)

# -----------------------
# 主入口（UPsert by url + 统计日志）
# -----------------------
@transaction.atomic
def collect_news_once(since_hours: int = 72) -> int:
    """
    采集一次所有已配置的 NewsSource：
    - 解析 RSS/JSON
    - 过滤时间：仅收集最近 since_hours 小时内的内容
    - upsert：按 url update_or_create（旧文补图/更新，新文新增）
    - 图片：按方案 B 处理为 16:9 统一尺寸后保存，写入本地 URL（若字段存在）
    返回新增的数量（仅“新建”的计入）
    """
    now = timezone.now()
    cutoff = now - timedelta(hours=since_hours)
    added_total = 0

    sources = NewsSource.objects.all()
    print(f"[collector] sources={sources.count()} cutoff={cutoff.isoformat()}")

    for src in sources:
        stats = defaultdict(int)
        name = getattr(src, "name", f"src#{src.pk}")
        try:
            for item in _iter_source_items(src):
                title = (item.get("title") or "").strip()
                url_val = (item.get("url") or "").strip()  # ← 统一字段
                if not title or not url_val:
                    stats["bad"] += 1
                    continue

                published_at = item.get("published_at")
                if isinstance(published_at, datetime) and published_at < cutoff:
                    stats["old"] += 1
                    continue

                # 图片标准化（可能是 None）
                img_url_source = item.get("image_url")
                final_img = process_and_store_image(img_url_source) if img_url_source else None
                if img_url_source and not final_img:
                    stats["img_fail"] += 1
                if not img_url_source:
                    stats["noimg"] += 1

                # === 核心：按 url 做 upsert ===
                defaults = {
                    "title": title,
                    "summary": (item.get("summary") or "").strip(),
                    "source": src,
                    "topic": getattr(src, "topic", None),
                    "published_at": published_at or now,
                }

                # 如果你的模型有 image_url 字段，就覆盖/保留旧值；若没有该字段，这里可删除两行
                try:
                    # final_img 有值则覆盖；无值保留旧值（F 表达式）
                    defaults["image_url"] = final_img if final_img else F("image_url")
                except Exception:
                    # 某些场景模型里没有 image_url 字段，忽略即可
                    pass

                obj, created = NewsItem.objects.update_or_create(
                    url=url_val,      # ← 用 url 唯一键
                    defaults=defaults,
                )

                if created:
                    stats["added"] += 1
                    added_total += 1
                else:
                    stats["updated"] += 1

        except Exception as e:
            stats["errors"] += 1
            print(f"[collector] {name} ERROR: {e}")

        print(
            f"[collector] {name} => "
            f"added={stats['added']} updated={stats['updated']} "
            f"old={stats['old']} bad={stats['bad']} "
            f"img_fail={stats['img_fail']} noimg={stats['noimg']}"
        )

    print(f"[collector] all done, added_total={added_total}")
    return added_total




