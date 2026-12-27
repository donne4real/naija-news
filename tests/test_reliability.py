"""Regression tests for backup runs, outage handling and page links."""
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from src import enrich, fetch, fx, render, run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEM = {"title": "Saved story", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-01T00:00:00+00:00",
        "summary": "A saved summary that is long enough to show.", "why": "w", "category": "National"}
WORDS = "budget fuel army court school market bank football music road water power rice bridge doctor union".split()


@pytest.fixture
def offline(tmp_path, monkeypatch):
    """Pipeline writing to tmp_path with no LLM, embedding or email keys."""
    out = tmp_path / "public"
    monkeypatch.setattr(run, "OUT_DIR", str(out))
    monkeypatch.setenv("PUBLISHED_FILE", str(tmp_path / "published.json"))
    for k in ("LLM_API_KEY", "LLM_FALLBACK_PROVIDER", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
              "BEEHIIV_API_KEY", "RESEND_API_KEY", "FORCE_RUN", "RERENDER_ONLY", "MIN_DIGEST_STORIES",
              "DIGEST_SIZE", "MAX_PER_CATEGORY", "TOP_N"):
        monkeypatch.setenv(k, "")
    monkeypatch.setattr(fx, "get_rates", lambda: {})
    monkeypatch.setattr(enrich, "fetch_many", lambda urls: [""] * len(urls))
    return out


def _feed(n):
    now = datetime.now(UTC)
    return [{"source": "Punch", "title": f"{w} {w}news {w}report", "link": f"https://x.ng/{w}",
             "summary": f"A long description about {w}. " * 5, "published": now} for w in WORDS[:n]]


def _run(items):
    with patch.object(fetch, "fetch_all", lambda sources: items):
        run.main()


def test_backup_run_rebuilds_every_site_file_without_touching_saved_digests(offline):
    # a fresh checkout holds only the committed digests, none of the generated site files
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    ddir = offline / "digests"
    ddir.mkdir(parents=True)
    (ddir / f"{today}.json").write_text(json.dumps({"date": today, "fx": {}, "items": [ITEM]}), encoding="utf-8")
    (ddir / f"{today}.html").write_text("committed page", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in ddir.iterdir()}
    with patch.object(fetch, "fetch_all", side_effect=AssertionError("must not fetch")):
        run.main()
    for name in ("index.html", "archive.html", "search.html", "404.html", "feed.xml", "sitemap.xml",
                 "robots.txt", "og.png", "digest.json", "search-index.json"):
        assert (offline / name).is_file(), name
    assert today in (offline / "feed.xml").read_text(encoding="utf-8")
    assert {p.name: p.read_bytes() for p in ddir.iterdir()} == before


def test_generated_site_files_are_not_tracked_in_git():
    tracked = subprocess.run(["git", "ls-files", "public"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert [f for f in tracked if not f.startswith("public/digests/")] == []


@pytest.mark.parametrize("count", [0, 4])
def test_too_few_stories_fails_the_run_and_leaves_no_digest(offline, count):
    with pytest.raises(SystemExit) as e:
        _run(_feed(count))
    assert e.value.code not in (0, None)
    assert not (offline / "digests").exists()
    assert not (offline.parent / "published.json").exists()


def test_llm_outage_still_publishes_a_full_digest(offline):
    _run(_feed(16))
    assert len(json.loads((offline / "digest.json").read_text(encoding="utf-8"))["items"]) == 15


def test_digest_page_navigation_links_are_root_relative(tmp_path):
    render.render_all([ITEM], "2026-12-01", str(tmp_path))
    page = (tmp_path / "digests" / "2026-12-01.html").read_text(encoding="utf-8")
    hrefs = [h for h in re.findall(r'href="([^"]*)"', page) if not h.startswith("http")]
    assert set(hrefs) == {"/search", "/archive", "/feed.xml"}


def test_pages_disclose_ai_summaries(tmp_path):
    render.render_all([ITEM], "2026-12-01", str(tmp_path))
    for name in ("index.html", "digests/2026-12-01.html"):
        assert "Summaries are AI-generated" in (tmp_path / name).read_text(encoding="utf-8"), name


def test_index_links_archive_once_and_search_page_ends_cleanly(tmp_path):
    render.render_all([ITEM], "2026-12-01", str(tmp_path))
    assert (tmp_path / "index.html").read_text(encoding="utf-8").count("Past roundups") == 1
    assert (tmp_path / "search.html").read_text(encoding="utf-8").rstrip().endswith("</html>")
