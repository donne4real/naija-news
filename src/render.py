import os
import json
import shutil
import html as _html
from datetime import datetime, timezone
from email.utils import format_datetime
from jinja2 import Environment, FileSystemLoader

from src.config import CATEGORIES, site_url


def _env():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = Environment(loader=FileSystemLoader(os.path.join(base, "templates")), autoescape=True)
    # block javascript:/data: links coming from third-party feeds
    env.filters["safe_url"] = lambda u: u if str(u or "").lower().startswith(("http://", "https://")) else "#"
    env.globals["site_url"] = site_url()
    env.globals["analytics_token"] = (os.getenv("CF_ANALYTICS_TOKEN") or "").strip()
    return env


def render_all(items, date_str, out_dir, fx=None, write_digest=True):
    """Write the whole site; write_digest=False leaves digests/{date}.html and .json alone."""
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "digests"), exist_ok=True)
    env = _env()
    digest_tpl = env.get_template("digest.html")
    index_tpl = env.get_template("index.html")

    # group by category in fixed order
    cats = CATEGORIES
    grouped = {c: [] for c in cats}
    for it in items:
        cat = it.get("category", "National")
        if cat not in grouped:
            cat = "National"
        grouped[cat].append(it)

    # scan existing digests for archive (always include today's digest)
    digests_dir = os.path.join(out_dir, "digests")
    digests = []
    if os.path.isdir(digests_dir):
        digests = sorted([f.replace(".html","") for f in os.listdir(digests_dir) if f.endswith(".html")], reverse=True)
    if date_str not in digests:
        digests = sorted(digests + [date_str], reverse=True)

    ctx = {
        "items": items,
        "grouped": grouped,
        "categories": [c for c in cats if grouped[c]],
        "fx": fx or {},
        "subscribe_url": os.getenv("BEEHIIV_SUBSCRIBE_URL", ""),
        "date": date_str,
        "digests": digests,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    if write_digest:
        with open(os.path.join(out_dir, "digests", f"{date_str}.html"), "w", encoding="utf-8") as f:
            f.write(digest_tpl.render(**ctx))

    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_tpl.render(latest_date=date_str, items=items, grouped=grouped, categories=[c for c in cats if grouped[c]], fx=fx or {}, digests=digests, subscribe_url=os.getenv("BEEHIIV_SUBSCRIBE_URL",""), turnstile_site_key=os.getenv("TURNSTILE_SITE_KEY",""), generated_at=ctx["generated_at"]))

    # archive page
    archive_tpl = env.get_template("archive.html")
    with open(os.path.join(out_dir, "archive.html"), "w", encoding="utf-8") as f:
        f.write(archive_tpl.render(digests=digests, generated_at=ctx["generated_at"]))

    with open(os.path.join(out_dir, "digest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": date_str, "fx": fx or {}, "items": items}, f, ensure_ascii=False, indent=2)

    # per-day json (for archive/search)
    if write_digest:
        with open(os.path.join(out_dir, "digests", f"{date_str}.json"), "w", encoding="utf-8") as f:
            json.dump({"date": date_str, "fx": fx or {}, "items": items}, f, ensure_ascii=False, indent=2)

    # build search index from all per-day json files
    search_items = []
    ddir = os.path.join(out_dir, "digests")
    if os.path.isdir(ddir):
        for fn in sorted(os.listdir(ddir)):
            if not fn.endswith(".json"):
                continue
            try:
                dd = json.load(open(os.path.join(ddir, fn), encoding="utf-8"))
            except Exception:
                continue
            for it in dd.get("items", []):
                search_items.append({
                    "date": dd.get("date", fn.replace(".json","")),
                    "title": it.get("title",""),
                    "summary": it.get("summary",""),
                    "category": it.get("category",""),
                    "sources": it.get("sources",[]),
                    "url": it.get("link",""),
                })
    with open(os.path.join(out_dir, "search-index.json"), "w", encoding="utf-8") as f:
        json.dump(search_items, f, ensure_ascii=False)

    # RSS feed: one item per daily digest (accumulated archive)
    site = site_url()
    rss_items = []
    for d in digests:
        desc_parts = []
        jpath = os.path.join(out_dir, "digests", f"{d}.json")
        if os.path.exists(jpath):
            try:
                dd = json.load(open(jpath, encoding="utf-8"))
                for it in dd.get("items", [])[:5]:
                    desc_parts.append(f"- {it.get('title','')} ({it.get('link','')})")
            except Exception:
                pass
        description = _html.escape("\n".join(desc_parts)) if desc_parts else f"Daily roundup for {d}"
        try:
            pub = format_datetime(datetime.strptime(d, "%Y-%m-%d").replace(hour=1, tzinfo=timezone.utc), usegmt=True)
        except ValueError:
            continue
        rss_items.append(f"""    <item>
      <title>Naija News Digest — {d}</title>
      <link>{site}/digests/{d}</link>
      <guid isPermaLink="true">{site}/digests/{d}.html</guid>
      <description>{description}</description>
      <pubDate>{pub}</pubDate>
    </item>""")
    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Naija News Digest</title>
    <link>{site}/</link>
    <atom:link href="{site}/feed.xml" rel="self" type="application/rss+xml" />
    <description>Daily roundup of top Nigerian news stories</description>
    <language>en</language>
    <lastBuildDate>{datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")}</lastBuildDate>
{chr(10).join(rss_items)}
  </channel>
</rss>"""
    with open(os.path.join(out_dir, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(rss)


    # static assets (OG image, ...) and 404 page
    static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
    if os.path.isdir(static_dir):
        for fn in os.listdir(static_dir):
            shutil.copy2(os.path.join(static_dir, fn), os.path.join(out_dir, fn))
    with open(os.path.join(out_dir, "404.html"), "w", encoding="utf-8") as f:
        f.write(env.get_template("404.html").render())

    # sitemap + robots
    urls = [f"{site}/", f"{site}/archive", f"{site}/search"] + [f"{site}/digests/{d}" for d in digests]  # Pages serves extensionless URLs; .html 308-redirects
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               + "\n".join(f"  <url><loc>{_html.escape(u)}</loc></url>" for u in urls) + "\n</urlset>\n")
    with open(os.path.join(out_dir, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(sitemap)
    with open(os.path.join(out_dir, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\nSitemap: {site}/sitemap.xml\n")

    # search page
    search_tpl = env.get_template("search.html")
    with open(os.path.join(out_dir, "search.html"), "w", encoding="utf-8") as f:
        f.write(search_tpl.render(generated_at=ctx["generated_at"]))
