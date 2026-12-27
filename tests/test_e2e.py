"""End-to-end tests: the whole pipeline with all network access mocked, and the
workflow's git commit script run against a throwaway repository."""

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime
from email.utils import format_datetime
from unittest.mock import MagicMock, patch

import pytest

from src import enrich, fetch, fx, run, sites, summarize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _rss(source, titles):
    now = format_datetime(datetime.now(UTC))
    items = "".join(
        f"<item><title>{t}</title><link>https://{source}.example/{i}?utm=x</link>"
        f"<description>{t} - details about the story.</description><pubDate>{now}</pubDate></item>"
        for i, t in enumerate(titles)
    )
    return f"<?xml version='1.0'?><rss version='2.0'><channel><title>{source}</title>{items}</channel></rss>".encode()


FEEDS = {
    "a": _rss("a", ["Senate passes 2027 budget after long debate", "Super Eagles beat Ghana in friendly",
                    "CBN holds interest rate steady", "Buy cheap shoes now, top 10 deals"]),
    "b": _rss("b", ["Senate passes 2027 budget after long debate in Abuja", "Fintech startup raises seed round in Lagos"]),
}


def _fake_get(url, **kw):
    resp = MagicMock()
    resp.content = FEEDS["a" if "//a." in url or url.endswith("/a") else "b"]
    resp.text = "<html><body><article>" + "Full article text about the story. " * 20 + "</article></body></html>"
    resp.raise_for_status.return_value = None
    resp.status_code = 200
    return resp


def _fake_llm(url, headers=None, json=None, **kw):
    stories = __import__("json").loads(json["messages"][1]["content"])["stories"]
    cats = ["Politics", "Sports", "Business", "Technology", "Other"]
    out = []
    for i, s in enumerate(stories):
        clickbait = "cheap shoes" in s["title"].lower()
        out.append({"id": s["id"], "summary": f"Summary of {s['title']} written by the model for readers.",
                    "why": "It matters.", "category": cats[i % len(cats)], "relevance": 8, "clickbait": clickbait})
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"choices": [{"message": {"content": __import__("json").dumps({"items": out})}}]}
    return resp


@pytest.fixture
def pipeline_env(tmp_path, monkeypatch):
    out = tmp_path / "public"
    seen = tmp_path / "published.json"
    monkeypatch.setattr(run, "OUT_DIR", str(out))
    monkeypatch.setenv("PUBLISHED_FILE", str(seen))
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "")
    monkeypatch.setenv("MIN_DIGEST_STORIES", "1")          # the mocked feeds are tiny
    for k in ("RESEND_API_KEY", "BEEHIIV_API_KEY", "FORCE_RUN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(sites, "SOURCES", [{"name": "A", "url": "https://a.example/feed"},
                                           {"name": "B", "url": "https://b.example/feed"}])
    monkeypatch.setattr(fx, "get_rates", lambda: {"usd": 1500.0, "gbp": 1900.0, "eur": 1650.0, "updated": None})
    return out, seen


def test_full_pipeline_with_mocked_network(pipeline_env, monkeypatch):
    out, seen = pipeline_env
    refreshed = []
    monkeypatch.setattr(run.fuel, "refresh_live", lambda: refreshed.append(1))
    with patch.object(fetch, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)), \
         patch.object(enrich, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)), \
         patch.object(summarize.httpx, "post", side_effect=_fake_llm):
        run.main()
    assert refreshed == [1]                                              # daily run updates the petrol price

    date = datetime.now(UTC).strftime("%Y-%m-%d")
    digest = json.loads((out / "digest.json").read_text(encoding="utf-8"))
    titles = [i["title"] for i in digest["items"]]
    assert digest["date"] == date
    assert not any("cheap shoes" in t.lower() for t in titles)          # clickbait filtered
    senate = [t for t in titles if t.startswith("Senate passes")]
    assert len(senate) == 1                                              # cross-source duplicate merged
    assert all("relevance" not in i and "clickbait" not in i and "_missing" not in i for i in digest["items"])
    for name in ("index.html", "archive.html", "feed.xml", "sitemap.xml", "robots.txt", "404.html", "search-index.json"):
        assert (out / name).is_file(), name
    assert (out / "digests" / f"{date}.html").is_file()

    # published.json is written (normalised-comparable links) only after render
    recorded = json.loads(seen.read_text(encoding="utf-8"))
    assert len(recorded) == len(digest["items"])


def test_second_run_same_day_is_skipped_and_forced_run_does_not_repeat_stories(pipeline_env, monkeypatch, caplog):
    out, seen = pipeline_env
    patches = (patch.object(fetch, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)),
               patch.object(enrich, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)),
               patch.object(summarize.httpx, "post", side_effect=_fake_llm))
    for p in patches:
        p.start()
    try:
        run.main()
        first = json.loads(seen.read_text(encoding="utf-8"))
        with caplog.at_level("INFO", logger="naija"):
            run.main()                              # same day: skipped
        assert "already exists" in caplog.text
        assert json.loads(seen.read_text(encoding="utf-8")) == first
        monkeypatch.setenv("FORCE_RUN", "1")
        run.main()                                  # forced: must not republish earlier stories
        second = json.loads(seen.read_text(encoding="utf-8"))
        assert set(first) <= set(second) and len(second) == len(set(second))
        digest = json.loads((out / "digest.json").read_text(encoding="utf-8"))
        assert not ({i["link"] for i in digest["items"]} & set(first))
    finally:
        for p in patches:
            p.stop()


def test_pipeline_does_not_record_links_when_render_fails(pipeline_env):
    out, seen = pipeline_env
    with patch.object(fetch, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)), \
         patch.object(enrich, "get_with_retry", side_effect=lambda url, **kw: _fake_get(url)), \
         patch.object(summarize.httpx, "post", side_effect=_fake_llm), \
         patch.object(run.render, "render_all", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            run.main()
    assert not seen.exists()


# ---- workflow-level: run the real "Commit daily digest" script in a throwaway repo ----

def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _commit_script():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", "digest.yml"), encoding="utf-8"))
    for step in wf["jobs"]["build-and-deploy"]["steps"]:
        if step.get("name", "").startswith("Commit daily digest"):
            return step["run"]
    raise AssertionError("commit step not found")


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None, reason="needs bash and git")
def test_workflow_commit_step_pushes_even_with_unstaged_files_and_a_moved_remote(tmp_path):
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(bare))
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", str(bare), str(seed))
    _git(seed, "config", "user.email", "t@t")
    _git(seed, "config", "user.name", "t")
    (seed / "public" / "digests").mkdir(parents=True)
    (seed / "public" / "index.html").write_text("old")
    (seed / "published.json").write_text("[]")
    (seed / "data").mkdir()
    (seed / "data" / "fuel.json").write_text("{}")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", "init")
    _git(seed, "push", "origin", "HEAD:main")

    runner = tmp_path / "runner"
    _git(tmp_path, "clone", str(bare), str(runner))
    (runner / "public" / "digests").mkdir(parents=True, exist_ok=True)
    # the pipeline output: a new digest, updated published.json, and an UNSTAGED generated index.html
    (runner / "public" / "digests" / "2026-12-09.html").write_text("digest")
    (runner / "published.json").write_text('["x"]')
    (runner / "public" / "index.html").write_text("new")

    # someone else pushes in the meantime (e.g. the other cron or a human)
    (seed / "README.md").write_text("hi")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", "concurrent")
    _git(seed, "push", "origin", "HEAD:main")

    subprocess.run(["bash", "-euo", "pipefail", "-c", _commit_script()], cwd=runner, check=True,
                   capture_output=True, text=True)
    log = _git(bare, "log", "--format=%s", "main")
    assert "Archive digest" in log and "concurrent" in log


def test_rerender_rebuilds_pages_from_saved_digests_without_network(tmp_path):
    out = tmp_path / "public"
    items = [{"title": "Saved story", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-01T00:00:00+00:00",
              "summary": "A saved summary that is long enough to show.", "why": "w", "category": "National"}]
    ddir = out / "digests"
    ddir.mkdir(parents=True)
    for d in ("2026-12-01", "2026-12-02"):
        (ddir / f"{d}.json").write_text(json.dumps({"date": d, "fx": {}, "items": items}), encoding="utf-8")
    with patch("requests.get", side_effect=AssertionError("network used")), patch("httpx.post", side_effect=AssertionError("network used")):
        assert run.rerender(str(out)) == 2
    assert (out / "digests" / "2026-12-01.html").is_file() and (out / "digests" / "2026-12-02.html").is_file()
    assert "Saved story" in (out / "index.html").read_text(encoding="utf-8")
    assert "2026-12-02" in (out / "digest.json").read_text(encoding="utf-8")   # newest wins the homepage
