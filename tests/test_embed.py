from datetime import datetime, timezone

import pytest

from src import dedup, embed, run


def _story(title, source, hour, link):
    return {"title": title, "link": link, "published": datetime(2026, 12, 9, hour, tzinfo=timezone.utc),
            "sources": [source], "snippets": [f"{title} snippet"], "items": [{"title": title}]}


def test_cosine_and_grouping():
    assert embed.cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert embed.cosine([1, 0], [0, 1]) == 0.0
    assert embed.cosine([0, 0], [1, 1]) == 0.0
    assert embed.group_similar([[1, 0], [0.99, 0.1], [0, 1]], thr=0.9) == [0, 0, 1]


def test_merge_stories_combines_sources_and_keeps_earliest():
    a = _story("Late headline", "B", 10, "https://b/1")
    b = _story("Early headline", "A", 8, "https://a/1")
    c = _story("Other", "C", 9, "https://c/1")
    out = dedup.merge_stories([a, b, c], [0, 0, 1])
    assert len(out) == 2
    m = out[0]
    assert m["sources"] == ["A", "B"] and m["title"] == "Early headline" and m["link"] == "https://a/1"
    assert len(m["items"]) == 2 and len(m["snippets"]) == 2


def test_disabled_without_key_or_flag(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert embed.embed_texts(["x"]) is None
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("SEMANTIC_DEDUP", "0")
    assert embed.embed_texts(["x"]) is None


def test_failure_returns_none(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("SEMANTIC_DEDUP", "1")

    def boom(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(embed.httpx, "post", boom)
    assert embed.embed_texts(["x", "y"]) is None


def test_drop_near_duplicates_uses_vectors():
    items = [{"title": "Alpha beta gamma"}, {"title": "Totally different words here"}, {"title": "Zed yak xan"}]
    vecs = [[1, 0], [0.98, 0.05], [0, 1]]
    assert len(run.drop_near_duplicates(items)) == 3
    kept = run.drop_near_duplicates(items, vectors=vecs)
    assert [i["title"] for i in kept] == ["Alpha beta gamma", "Zed yak xan"]
