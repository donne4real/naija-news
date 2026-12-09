import os
import re
import feedparser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from dateutil import parser as dateparser

from src.config import log, get_with_retry


def _parse_date(entry):
    for key in ("published", "updated", "created"):
        val = entry.get(key)
        if val:
            try:
                dt = dateparser.parse(val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except Exception:
                pass
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime(*st[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    # no usable date: assume a day old so undated items never outrank fresh ones
    return datetime.now(timezone.utc) - timedelta(hours=24)


def _clean_html(html):
    if not html:
        return ""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    # strip common "read more" tails
    for tail in ("Read More", "Read more", "Continue reading", "…", "..."):
        if text.endswith(tail):
            text = text[: -len(tail)].strip()
    # remove any trailing "Read More" fragment
    text = re.sub(r"\s*Read More\.?\s*$", "", text, flags=re.I)
    return text


def fetch_source(src, cap=None):
    if cap is None:
        cap = int(os.getenv("FEED_CAP") or "30")
    items = []
    try:
        r = get_with_retry(src["url"])
        feed = feedparser.parse(r.content)
        for e in feed.entries[:cap]:
            body = _clean_html((e.get("content") or [{}])[0].get("value", ""))
            summary = _clean_html(e.get("summary") or e.get("description") or "")
            if len(body) > len(summary):
                summary = body[:2500]  # full text shipped in the feed: no need to scrape the page
            items.append({
                "source": src["name"],
                "title": (e.get("title") or "").strip(),
                "link": (e.get("link") or "").strip(),
                "summary": summary,
                "published": _parse_date(e),
            })
        log.info(f"[fetch] {src['name']}: {len(items)} items")
    except Exception as ex:
        log.warning(f"[fetch] {src['name']} failed: {ex}")
    return items


def fetch_all(sources, cap=None):
    if cap is None:
        cap = int(os.getenv("FEED_CAP") or "30")
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda s: fetch_source(s, cap=cap), sources))
    return [item for items in results for item in items]
