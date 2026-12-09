"""Unit tests for Naija News Digest pipeline (dedup, rank, summarize, render, publish)."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from src import dedup, publish, render, summarize


def _make_item(title, source, link, hours_ago=1, summary="Sample summary text."):
    return {
        "title": title,
        "source": source,
        "link": link,
        "published": datetime.now(timezone.utc) - timedelta(hours=hours_ago),
        "summary": summary,
    }


def test_dedup_merges_similar_headlines_and_tracks_sources():
    items = [
        _make_item("CBN raises benchmark interest rate to combat inflation", "Punch", "https://punch.ng/1", hours_ago=2),
        _make_item("CBN raises benchmark interest rate to combat inflation in Nigeria", "Vanguard", "https://vanguard.ng/1", hours_ago=1),
        _make_item("Super Eagles qualify for AFCON knockout stage", "Channels", "https://channels.tv/2", hours_ago=1),
    ]
    stories = dedup.dedup(items, threshold=0.45)
    assert len(stories) == 2
    cbn = next(s for s in stories if "CBN" in s["title"])
    assert cbn["sources"] == ["Punch", "Vanguard"]
    assert cbn["link"] == "https://punch.ng/1"  # keeps earliest published


def test_rank_prioritizes_multi_source_and_recent():
    now = datetime.now(timezone.utc)
    stories = [
        {"title": "Old Single", "sources": ["A"], "published": now - timedelta(hours=40)},
        {"title": "Multi Source", "sources": ["A", "B", "C"], "published": now - timedelta(hours=5)},
        {"title": "Fresh Single", "sources": ["A"], "published": now - timedelta(hours=1)},
    ]
    ranked = dedup.rank(stories, top_n=2)
    assert ranked[0]["title"] == "Multi Source"
    assert ranked[1]["title"] == "Fresh Single"


def test_summarize_helpers_and_offline_fallback():
    assert summarize._norm_cat("business") == "Business"
    assert summarize._norm_cat("tech") == "Technology"
    assert summarize._norm_cat("unknown-xyz") == "National"

    assert summarize._needs_retry("Too short") is True
    assert summarize._needs_retry("A long enough sentence that still says read more at the end of it all.") is True
    assert summarize._needs_retry("Nigeria's central bank kept interest rates steady on Tuesday to stabilize the naira and curb inflation pressures.") is False

    now = datetime.now(timezone.utc)
    raw = [
        {
            "title": "Lagos rail line opens new station",
            "sources": ["Punch"],
            "link": "https://punch.ng/rail",
            "published": now,
            "snippets": ["The Lagos Red Line expanded commuter capacity across the mainland corridor."],
        }
    ]
    out = summarize._fallback(raw)
    assert len(out) == 1
    assert out[0]["category"] == "National"
    assert "Lagos Red Line" in out[0]["summary"]


def test_render_all_generates_html_json_search_and_rss(tmp_path):
    items = [
        {
            "title": "Naira stabilizes at official window",
            "sources": ["BusinessDay", "Punch"],
            "link": "https://businessday.ng/naira",
            "published": "2026-11-23T01:00:00+00:00",
            "summary": "The naira traded steadily after improved FX liquidity inflows.",
            "why": "Lower FX volatility eases import costs for businesses.",
            "category": "Business",
        },
        {
            "title": "TechCabal reports fintech funding rebound",
            "sources": ["TechCabal"],
            "link": "https://techcabal.com/fintech",
            "published": "2026-11-23T01:00:00+00:00",
            "summary": "Nigerian fintech startups closed fresh seed and Series A rounds.",
            "why": "Signals renewed investor confidence in local payments infrastructure.",
            "category": "Technology",
        },
    ]
    fx = {"usd": 1550.25, "gbp": 1980.10, "eur": 1690.50}
    render.render_all(items, "2026-11-23", str(tmp_path), fx=fx)

    assert (tmp_path / "index.html").is_file()
    assert (tmp_path / "archive.html").is_file()
    assert (tmp_path / "digests" / "2026-11-23.html").is_file()
    assert (tmp_path / "digests" / "2026-11-23.json").is_file()

    digest_json = json.loads((tmp_path / "digest.json").read_text(encoding="utf-8"))
    assert digest_json["date"] == "2026-11-23"
    assert len(digest_json["items"]) == 2

    search_idx = json.loads((tmp_path / "search-index.json").read_text(encoding="utf-8"))
    assert len(search_idx) == 2

    rss_xml = (tmp_path / "feed.xml").read_text(encoding="utf-8")
    assert "<rss version=\"2.0\"" in rss_xml
    assert "GMT" in rss_xml  # RFC-822 pubDate
    assert (tmp_path / "sitemap.xml").is_file()
    assert "Sitemap:" in (tmp_path / "robots.txt").read_text()
    assert "Naija News Digest — 2026-11-23" in rss_xml


def test_publish_html_and_resend_mock(monkeypatch):
    items = [
        {
            "title": "Headline One",
            "sources": ["Punch"],
            "link": "https://punch.ng/1",
            "summary": "Concise summary of the top Nigerian story.",
            "why": "Impacts households nationwide.",
            "category": "National",
        }
    ]
    html = publish._build_html(items, "2026-11-23", {"usd": 1550.0, "gbp": 1950.0, "eur": 1680.0})
    assert "Naija News Digest" in html
    assert "1550.00" in html
    assert "Headline One" in html

    # Unconfigured returns False cleanly
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("BEEHIIV_API_KEY", raising=False)
    assert publish.send_resend(items, "2026-11-23") is False

    # Configured sends expected payload
    monkeypatch.setenv("RESEND_API_KEY", "re_test_12345")
    monkeypatch.setenv("RESEND_TO", "reader@example.com")
    monkeypatch.setenv("RESEND_FROM", "Naija News <digest@example.com>")
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    with patch("httpx.post", return_value=mock_resp) as mock_post:
        assert publish.send_resend(items, "2026-11-23") is True
        assert mock_post.call_count == 1
        sent_json = mock_post.call_args.kwargs["json"]
        assert sent_json["to"] == ["reader@example.com"]
        assert "2026-11-23" in sent_json["subject"]


def test_normalize_url_collapses_variants():
    a = dedup.normalize_url("https://www.punchng.com/story-1/?utm_source=x#top")
    b = dedup.normalize_url("http://punchng.com/story-1")
    assert a == b == "punchng.com/story-1"


def test_email_html_escapes_untrusted_text():
    items = [{
        "title": "<script>alert(1)</script>", "sources": ["A"], "summary": "<img src=x onerror=1>",
        "why": "<b>x</b>", "link": "javascript:alert(1)", "category": "National",
    }]
    out = publish._build_html(items, "2026-12-09", None)
    assert "<script>" not in out and "<img" not in out
    assert "javascript:" not in out


def _story(n, cat="National", **kw):
    d = {"title": f"Story {n}", "link": f"https://x.ng/{n}", "category": cat,
         "sources": ["A"], "published": datetime.now(timezone.utc)}
    d.update(kw)
    return d


def test_balance_respects_per_category_cap_and_total():
    from src import run
    items = [_story(i, "Politics") for i in range(6)] + [_story(10 + i, "Sports") for i in range(2)]
    out, counts = run.balance(items, cap=15, per_cat=3)
    assert counts["Politics"] == 3 and counts["Sports"] == 2
    assert len(out) == 5  # no backfill past the per-category cap


def test_filter_quality_drops_clickbait_and_irrelevant():
    from src import run
    items = [_story(i, relevance=8, clickbait=False) for i in range(4)]
    items += [_story(90, relevance=1, clickbait=False), _story(91, relevance=9, clickbait=True)]
    kept, dropped = run.filter_quality(items, min_relevance=4)
    assert dropped == 2 and len(kept) == 4
    assert all("relevance" not in k and "clickbait" not in k for k in kept)


def test_filter_quality_keeps_all_when_model_is_overharsh():
    from src import run
    items = [_story(i, relevance=0, clickbait=False) for i in range(6)]
    kept, dropped = run.filter_quality(items, min_relevance=4)
    assert len(kept) == 6 and dropped == 0


def test_norm_cat_exact_and_synonyms():
    assert summarize._norm_cat("Tech") == "Technology"
    assert summarize._norm_cat("sport") == "Sports"
    assert summarize._norm_cat("a") == "National"  # no more loose substring matching
    assert summarize._norm_cat("nation") == "National"


def test_call_llm_handles_missing_ids_and_bad_fields():
    stories = [
        {"title": "One", "sources": ["A"], "link": "https://x.ng/1",
         "published": datetime.now(timezone.utc), "snippets": ["Snippet one is here."]},
        {"title": "Two", "sources": ["B"], "link": "https://x.ng/2",
         "published": datetime.now(timezone.utc), "snippets": ["Snippet two is here."]},
    ]
    content = json.dumps({"items": [
        {"id": "1", "summary": "A good summary of story one that is long enough.", "why": "Matters.",
         "category": "tech", "relevance": "not-a-number", "clickbait": "yes"},
        "garbage",
    ]})
    resp = MagicMock()
    resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    with patch.object(summarize, "_post_chat", return_value=resp):
        out = summarize._call_llm("openai", "http://x", "m", "k", stories)
    assert out[0]["category"] == "Technology" and out[0]["relevance"] == 5
    assert out[0]["clickbait"] is False  # only a real boolean True counts
    assert out[1]["_missing"] is True and "Snippet two" in out[1]["summary"]


def test_fetch_date_fallback_is_not_now():
    from src import fetch
    d = fetch._parse_date({})
    assert d < datetime.now(timezone.utc) - timedelta(hours=23)


def test_get_with_retry_retries_5xx_then_succeeds(monkeypatch):
    from src import config
    monkeypatch.setattr(config.time, "sleep", lambda s: None)
    bad = MagicMock(status_code=503)
    good = MagicMock(status_code=200)
    good.raise_for_status.return_value = None
    with patch.object(config.requests, "get", side_effect=[bad, good]) as g:
        assert config.get_with_retry("http://x") is good
        assert g.call_count == 2


def test_resend_sends_one_message_per_recipient(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "k")
    monkeypatch.setenv("RESEND_TO", "a@x.com, b@x.com")
    ok = MagicMock()
    ok.raise_for_status.return_value = None
    items = [{"title": "T", "sources": ["A"], "summary": "S", "link": "https://x.ng/1", "category": "National"}]
    with patch("httpx.post", return_value=ok) as post:
        assert publish.send_resend(items, "2026-12-09") is True
        assert post.call_count == 2
        assert [c.kwargs["json"]["to"] for c in post.call_args_list] == [["a@x.com"], ["b@x.com"]]
        assert "text" in post.call_args.kwargs["json"]


def test_dedup_merges_contained_headline_but_not_shared_name_only():
    items = [
        _make_item("Tinubu signs 2027 budget into law", "Punch", "https://p.ng/1"),
        _make_item("President Tinubu signs 2027 budget into law at Aso Rock ceremony", "Vanguard", "https://v.ng/1"),
        _make_item("Tinubu visits Lagos flood victims", "Channels", "https://c.ng/1"),
    ]
    stories = dedup.dedup(items, threshold=0.6)
    assert len(stories) == 2
    merged = next(s for s in stories if len(s["sources"]) == 2)
    assert merged["sources"] == ["Punch", "Vanguard"]


def test_entertainment_category_is_recognised():
    assert summarize._norm_cat("Music") == "Entertainment"
    assert summarize._norm_cat("entertainment") == "Entertainment"


def test_render_writes_404_og_image_and_optional_analytics(tmp_path, monkeypatch):
    items = [{"title": "T", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-09T01:00:00+00:00",
              "summary": "A summary that is long enough to be shown.", "why": "w", "category": "National"}]
    monkeypatch.delenv("CF_ANALYTICS_TOKEN", raising=False)
    render.render_all(items, "2026-12-09", str(tmp_path))
    assert (tmp_path / "404.html").is_file() and (tmp_path / "og.png").is_file()
    assert "cloudflareinsights" not in (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "/og.png" in (tmp_path / "index.html").read_text(encoding="utf-8")
    monkeypatch.setenv("CF_ANALYTICS_TOKEN", "tok123")
    render.render_all(items, "2026-12-09", str(tmp_path))
    assert "tok123" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_drop_near_duplicates_removes_followups_but_keeps_distinct_stories():
    from src import run
    items = [
        _story(1, title="Soyombo, Ojukwu appear in court for trial over alleged cyberstalking"),
        _story(2, title="AGF intervenes in Soyombo, Ojukwu's cyberstalking trial, seeks meeting"),
        _story(3, title="Kano gov orders probe into 12-year-old killed by stray bullet"),
        _story(4, title="Kano gov mourns vigilante commander, scholarship board official"),
    ]
    out = run.drop_near_duplicates(items)
    assert [i["link"] for i in out] == ["https://x.ng/1", "https://x.ng/3", "https://x.ng/4"]


def test_pages_have_valid_json_ld_and_accessible_markup(tmp_path):
    import re
    items = [{"title": 'Quote " and <b>tag</b>', "sources": ["A"], "link": "https://x.ng/1?a=1&b=2",
              "published": "2026-12-09T01:00:00+00:00", "summary": "A summary long enough to display.",
              "why": "w", "category": "National"}]
    render.render_all(items, "2026-12-09", str(tmp_path))
    for page in ("index.html", "digests/2026-12-09.html"):
        html = (tmp_path / page).read_text(encoding="utf-8")
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        assert len(blocks) == 1
        data = json.loads(blocks[0])
        assert data["mainEntity"]["itemListElement"][0]["url"] == "https://x.ng/1?a=1&b=2"
        assert "</script>" not in blocks[0] and "<b>" not in blocks[0]   # tojson escapes markup
        assert 'role="main"' in html and "prefers-color-scheme" in html
    search = (tmp_path / "search.html").read_text(encoding="utf-8")
    assert 'aria-label="Search past stories"' in search


def test_canonical_sitemap_and_feed_links_use_extensionless_urls(tmp_path):
    import re
    items = [{"title": "T", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-09T01:00:00+00:00",
              "summary": "A summary long enough to display.", "why": "w", "category": "National"}]
    render.render_all(items, "2026-12-09", str(tmp_path))
    page = (tmp_path / "digests" / "2026-12-09.html").read_text(encoding="utf-8")
    assert 'rel="canonical" href="https://naija-news.pages.dev/digests/2026-12-09"' in page
    assert ".html" not in re.search(r'<meta property="og:url" content="([^"]*)"', page).group(1)
    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
    assert ".html" not in sitemap and "/digests/2026-12-09<" in sitemap
    feed = (tmp_path / "feed.xml").read_text(encoding="utf-8")
    assert "<link>https://naija-news.pages.dev/digests/2026-12-09</link>" in feed
    assert 'isPermaLink="true">https://naija-news.pages.dev/digests/2026-12-09.html<' in feed  # guid kept stable
