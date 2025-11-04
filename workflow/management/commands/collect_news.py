# filename: workflow/management/commands/collect_news.py
import re
from datetime import timedelta
from typing import Optional, Tuple

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction

from workflow.models_home import NewsSource, NewsItem, Topic  # noqa

# 可选：RSS 解析
try:
    import feedparser  # pip install feedparser
except Exception:
    feedparser = None

IMG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.I)


def _first_img_from_html(html: str) -> Optional[str]:
    if not html:
        return None
    m = IMG_RE.search(html)
    return m.group(1) if m else None


def _pick_thumbnail(entry) -> Optional[str]:
    # 优先读 media:content / media:thumbnail
    for key in ("media_content", "media_thumbnail"):
        data = getattr(entry, key, None) or entry.get(key) if isinstance(entry, dict) else None
        if data:
            if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("url"):
                return data[0]["url"]
            if isinstance(data, dict) and data.get("url"):
                return data["url"]
    # 其次从 summary 抓第一张 <img>
    summary = getattr(entry, "summary", None) or entry.get("summary") if isinstance(entry, dict) else None
    return _first_img_from_html(summary or "")


class Command(BaseCommand):
    help = "Collect news from NewsSource into NewsItem (no image_url field; thumbnail stored in tags['thumbnail'])."

    def add_arguments(self, parser):
        parser.add_argument("--since-hours", type=int, default=72)

    def handle(self, *args, **opts):
        since_hours = int(opts["since_hours"])
        cutoff = timezone.now() - timedelta(hours=since_hours)
        self.stdout.write(f"[collect_news] starting… (since_hours={since_hours})")
        sources = NewsSource.objects.filter(enabled=True).order_by("id")
        self.stdout.write(f"[collector] sources={sources.count()} cutoff={cutoff.isoformat()}")

        added_total = 0
        for src in sources:
            try:
                a, u, o, b, img_fail, noimg = self._collect_one(src, cutoff)
                self.stdout.write(
                    f"[collector] {src.name} => added={a} updated={u} old={o} bad={b} img_fail={img_fail} noimg={noimg}"
                )
                added_total += a
            except Exception as e:
                self.stdout.write(f"[collector] {src.name} ERROR: {e}")
                self.stdout.write(f"[collector] {src.name} => added=0 updated=0 old=0 bad=0 img_fail=0 noimg=0")

        self.stdout.write(f"[collector] all done, added_total={added_total}")
        self.stdout.write(f"[collect_news] done. Added ~{added_total} item(s).")

    @transaction.atomic
    def _collect_one(self, src: NewsSource, cutoff) -> Tuple[int, int, int, int, int, int]:
        added = updated = old = bad = img_fail = noimg = 0

        if src.kind == "rss":
            if not feedparser:
                raise RuntimeError("feedparser not installed")
            if not src.url:
                return (0, 0, 0, 0, 0, 0)
            feed = feedparser.parse(src.url)
            entries = getattr(feed, "entries", []) or []
            for e in entries:
                title = getattr(e, "title", "") or ""
                link = getattr(e, "link", "") or ""
                if not title or not link:
                    bad += 1
                    continue

                # 时间
                published_at = None
                for tm_attr in ("published_parsed", "updated_parsed"):
                    tm = getattr(e, tm_attr, None)
                    if tm:
                        try:
                            from django.utils import timezone
                            import datetime
                            published_at = timezone.make_aware(datetime.datetime(*tm[:6]))
                            break
                        except Exception:
                            pass
                if published_at and published_at < cutoff:
                    old += 1
                    continue

                # 摘要 & 缩略图
                summary = getattr(e, "summary", "") or ""
                thumb = _pick_thumbnail(e)
                try:
                    obj, created = NewsItem.objects.update_or_create(
                        title=title.strip(),
                        url=link.strip(),
                        defaults=dict(
                            source=src,
                            topic=src.topic,
                            summary=summary,
                            published_at=published_at,
                            pinned=False,
                        ),
                    )
                    # 处理 thumbnail 存入 tags（不再写 image_url）
                    tags = dict(obj.tags or {})
                    if thumb:
                        tags["thumbnail"] = thumb
                    else:
                        noimg += 1
                    obj.tags = tags
                    obj.save(update_fields=["tags"])
                    if created:
                        added += 1
                    else:
                        updated += 1
                except Exception:
                    img_fail += 1

        elif src.kind == "json":
            # 你的 JSON 源结构可能不同：期望至少包含 title/link/summary/published
            # 这里给一个通用示例：GET 到一个 list[dict]
            import json, urllib.request
            if not src.url:
                return (0, 0, 0, 0, 0, 0)
            with urllib.request.urlopen(src.url) as fp:
                data = json.loads(fp.read().decode("utf-8", errors="ignore"))
            for e in (data or []):
                title = (e.get("title") or "").strip()
                link = (e.get("link") or e.get("url") or "").strip()
                if not title or not link:
                    bad += 1
                    continue
                summary = (e.get("summary") or e.get("desc") or "").strip()
                published_at = None
                if e.get("published"):
                    try:
                        from dateutil import parser as dtp
                        published_at = dtp.parse(e["published"])
                    except Exception:
                        pass
                if published_at and published_at < cutoff:
                    old += 1
                    continue

                thumb = e.get("thumbnail") or e.get("image") or _first_img_from_html(summary)
                try:
                    obj, created = NewsItem.objects.update_or_create(
                        title=title,
                        url=link,
                        defaults=dict(
                            source=src,
                            topic=src.topic,
                            summary=summary,
                            published_at=published_at,
                            pinned=False,
                        ),
                    )
                    tags = dict(obj.tags or {})
                    if thumb:
                        tags["thumbnail"] = thumb
                    else:
                        noimg += 1
                    obj.tags = tags
                    obj.save(update_fields=["tags"])
                    if created:
                        added += 1
                    else:
                        updated += 1
                except Exception:
                    img_fail += 1

        else:
            # manual 源：不做自动采集
            pass

        return added, updated, old, bad, img_fail, noimg



