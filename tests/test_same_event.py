"""Stories about one event, worded differently, must appear once with the current facts."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

import test_e2e as e2e
from src import enrich, fetch, run, summarize


def _item(n, title, published="2026-12-29T03:00:00+00:00", sources=("Punch",)):
    return {"title": title, "sources": list(sources), "link": f"https://x.ng/{n}", "published": published,
            "summary": f"Summary of {title}.", "why": "w", "category": "National"}


CRASH_OLD = _item(1, "XE Jet aircraft crashes near Owerri airport, kills one", sources=("Punch", "Tribune"))
MTN = _item(2, "MTN Nigeria to pay $540 million for spectrum")
CRASH_NEW = _item(3, "Imo crash: Four crew members killed", "2026-12-29T06:06:32+00:00", ("Vanguard", "Punch"))
CUBA = _item(4, "How world leaders reacted to US attack on Cuba")
ITEMS = [CRASH_OLD, MTN, CRASH_NEW, CUBA]


def _items():
    return [dict(i) for i in ITEMS]


def _reply(content):
    resp = MagicMock()
    resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    return resp


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "")
    post = MagicMock()
    monkeypatch.setattr(summarize, "_post_chat", post)
    return post


def test_merge_keeps_the_chosen_report_at_the_best_rank_with_all_sources():
    out = run.merge_same_event(_items(), [([0, 2], 2)])
    assert [i["link"] for i in out] == [CRASH_NEW["link"], MTN["link"], CUBA["link"]]
    assert out[0]["title"] == CRASH_NEW["title"] and out[0]["summary"] == CRASH_NEW["summary"]
    assert out[0]["sources"] == ["Punch", "Tribune", "Vanguard"]
    assert out[0]["_also"] == [CRASH_OLD["link"]]


def test_model_groups_are_returned_as_positions(model):
    model.return_value = _reply(json.dumps({"groups": [{"ids": [1, 3], "keep": 3}]}))
    assert summarize.find_same_event(_items()) == [([0, 2], 2)]
    sent = json.loads(model.call_args.args[2]["messages"][1]["content"])["stories"]
    assert sent[2] == {"id": 3, "title": CRASH_NEW["title"], "published": CRASH_NEW["published"],
                       "summary": CRASH_NEW["summary"]}


def test_newest_report_is_kept_when_the_model_names_no_valid_one(model):
    model.return_value = _reply(json.dumps({"groups": [{"ids": [3, 1], "keep": 2}]}))
    assert summarize.find_same_event(_items()) == [([0, 2], 2)]


@pytest.mark.parametrize("groups", [
    [{"ids": [1], "keep": 1}],                                     # a group of one
    [{"ids": [1, 1], "keep": 1}],                                  # the same story twice
    [{"ids": [1, 99], "keep": 1}],                                 # unknown id
    ["junk", {"ids": "1,3"}, {"keep": 1}],                         # wrong shapes
])
def test_malformed_groups_are_ignored(model, groups):
    model.return_value = _reply(json.dumps({"groups": groups}))
    assert summarize.find_same_event(_items()) == []


def test_a_story_joins_only_one_group(model):
    model.return_value = _reply(json.dumps({"groups": [{"ids": [1, 3], "keep": 3}, {"ids": [3, 4], "keep": 4}]}))
    assert summarize.find_same_event(_items()) == [([0, 2], 2)]


def test_grouping_that_would_remove_most_stories_is_ignored(model):
    model.return_value = _reply(json.dumps({"groups": [{"ids": [1, 2, 3, 4], "keep": 1}]}))
    assert summarize.find_same_event(_items()) == []


@pytest.mark.parametrize("broken", [_reply("not json"), _reply('{"items": []}'), RuntimeError("down")])
def test_failure_leaves_the_digest_as_it_was(model, broken):
    model.side_effect = [broken]
    assert summarize.find_same_event(_items()) == []


def test_fallback_model_is_used_when_the_main_one_fails(model, monkeypatch):
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "mistral")
    monkeypatch.setenv("MISTRAL_API_KEY", "k2")
    model.side_effect = [RuntimeError("down"), _reply(json.dumps({"groups": [{"ids": [1, 3], "keep": 3}]}))]
    assert summarize.find_same_event(_items()) == [([0, 2], 2)]


pipeline_env = e2e.pipeline_env


def test_pipeline_publishes_one_report_and_remembers_the_other(pipeline_env, monkeypatch):
    out, seen = pipeline_env
    monkeypatch.setitem(e2e.FEEDS, "a", e2e._rss("a", ["XE Jet aircraft goes down near Owerri airport",
                                                       "CBN holds interest rate steady", "Super Eagles beat Ghana"]))
    monkeypatch.setitem(e2e.FEEDS, "b", e2e._rss("b", ["Imo tragedy: four crew members killed"]))

    def llm(url, headers=None, json=None, **kw):
        body = __import__("json")
        stories = body.loads(json["messages"][1]["content"])["stories"]
        if "text" in stories[0]:
            return e2e._fake_llm(url, headers=headers, json=json, **kw)
        ids = {s["title"].split()[0]: s["id"] for s in stories}
        resp = _reply(body.dumps({"groups": [{"ids": [ids["XE"], ids["Imo"]], "keep": ids["Imo"]}]}))
        resp.status_code = 200
        return resp

    monkeypatch.setattr(fetch, "get_with_retry", lambda url, **kw: e2e._fake_get(url))
    monkeypatch.setattr(enrich, "get_with_retry", lambda url, **kw: e2e._fake_get(url))
    monkeypatch.setattr(summarize.httpx, "post", llm)
    run.main()

    date = datetime.now(UTC).strftime("%Y-%m-%d")
    items = json.loads((out / "digests" / f"{date}.json").read_text(encoding="utf-8"))["items"]
    titles = [i["title"] for i in items]
    assert "Imo tragedy: four crew members killed" in titles and len(titles) == 3
    assert not any(t.startswith("XE Jet") for t in titles)
    assert all("_also" not in i for i in items)
    assert any("a.example/0" in u for u in json.loads(seen.read_text(encoding="utf-8")))  # not repeated tomorrow


@pytest.mark.parametrize("answer", [
    '```json\n{"groups": [{"ids": [1, 3], "keep": 3}]}\n```\n\n**Analysis:** stories {1} and [3] match.',
    'Looking through the digest {today}:\n\n{"groups": [{"ids": [1, 3], "keep": 3}]}',
])
def test_commentary_around_the_answer_is_ignored(model, answer):
    model.return_value = _reply(answer)
    assert summarize.find_same_event(_items()) == [([0, 2], 2)]
