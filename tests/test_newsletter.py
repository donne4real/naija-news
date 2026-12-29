"""Daily newsletter: one Resend broadcast per digest, sent after the site is deployed."""
import json
import os
from unittest.mock import MagicMock

import httpx
import pytest

from src import publish, run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = "2026-12-28"
NAME = f"Naija News Digest {DAY}"
SEGMENT = "78261eea-8f8b-4381-83c6-79fa7120f1cf"
ITEM = {"title": "Saved story", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-28T00:00:00+00:00",
        "summary": "A saved summary that is long enough.", "why": "w", "category": "National"}


def _resp(status, body):
    return httpx.Response(status, json=body, request=httpx.Request("GET", "https://api.resend.com/broadcasts"))


@pytest.fixture
def resend(tmp_path, monkeypatch):
    """A saved digest, valid settings and a fake Resend API with no earlier broadcasts."""
    (tmp_path / "digests").mkdir()
    (tmp_path / "digests" / f"{DAY}.json").write_text(json.dumps({"date": DAY, "fx": {"usd": 1395.4}, "items": [ITEM]}), encoding="utf-8")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("RESEND_SEGMENT_ID", SEGMENT)
    monkeypatch.setenv("RESEND_FROM", "Naija News <digest@example.com>")
    api = MagicMock(out=str(tmp_path))
    api.get.return_value = _resp(200, {"data": [{"name": "Naija News Digest 2026-12-27", "status": "sent"}]})
    api.post.return_value = _resp(201, {"id": "b1"})
    monkeypatch.setattr(httpx, "get", api.get)
    monkeypatch.setattr(httpx, "post", api.post)
    return api


def test_sends_todays_digest_to_the_segment(resend):
    assert publish.send_daily(DAY, resend.out) is True
    (url,), kw = resend.post.call_args
    body = kw["json"]
    assert url == "https://api.resend.com/broadcasts"
    assert body["segment_id"] == SEGMENT and body["from"] == "Naija News <digest@example.com>"
    assert body["name"] == NAME and body["send"] is True and DAY in body["subject"]
    assert "Saved story" in body["html"] and "1395.40" in body["html"]


def test_email_has_a_working_unsubscribe_link(resend):
    publish.send_daily(DAY, resend.out)
    html = resend.post.call_args.kwargs["json"]["html"]
    assert 'href="{{{RESEND_UNSUBSCRIBE_URL}}}"' in html.replace("'", '"')
    assert "reply with" not in html


def test_story_text_cannot_use_resend_placeholders():
    html = publish._build_html([{**ITEM, "title": "Hi {{{contact.email}}}"}], DAY, None)
    assert "{{{contact" not in html


def test_does_not_send_the_same_digest_twice(resend):
    resend.get.return_value = _resp(200, {"data": [{"name": NAME, "status": "sent"}]})
    assert publish.send_daily(DAY, resend.out) is False
    resend.post.assert_not_called()


def test_does_not_send_when_earlier_sends_cannot_be_checked(resend):
    resend.get.return_value = _resp(500, {"message": "oops"})
    with pytest.raises(publish.SendError):
        publish.send_daily(DAY, resend.out)
    resend.post.assert_not_called()


def test_unsent_draft_is_reported(resend):
    resend.get.return_value = _resp(200, {"data": [{"name": NAME, "status": "draft"}]})
    with pytest.raises(publish.SendError, match="draft"):
        publish.send_daily(DAY, resend.out)


def test_rejected_send_reports_the_reason(resend):
    resend.post.return_value = _resp(403, {"message": "The domain is not verified"})
    with pytest.raises(publish.SendError, match="domain is not verified"):
        publish.send_daily(DAY, resend.out)


def test_timeout_is_not_retried_within_a_run(resend):
    resend.post.side_effect = httpx.ReadTimeout("slow")
    with pytest.raises(publish.SendError):
        publish.send_daily(DAY, resend.out)
    assert resend.post.call_count == 1


def test_api_key_pasted_as_segment_id_is_explained_without_showing_it(resend, monkeypatch):
    monkeypatch.setenv("RESEND_SEGMENT_ID", "re_secretvalue")
    with pytest.raises(publish.SendError, match="RESEND_SEGMENT_ID") as e:
        publish.send_daily(DAY, resend.out)
    assert "secretvalue" not in str(e.value)
    resend.post.assert_not_called()


@pytest.mark.parametrize("missing", ["RESEND_SEGMENT_ID", "RESEND_FROM"])
def test_partial_settings_are_an_error(resend, monkeypatch, missing):
    monkeypatch.setenv(missing, "")
    with pytest.raises(publish.SendError, match=missing):
        publish.send_daily(DAY, resend.out)


def test_nothing_happens_when_email_is_not_set_up(resend, monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "")
    assert publish.send_daily(DAY, resend.out) is False
    resend.get.assert_not_called()


def test_nothing_is_sent_without_a_digest_for_the_day(resend):
    assert publish.send_daily("2026-12-29", resend.out) is False
    resend.post.assert_not_called()


def test_command_fails_visibly(monkeypatch, capsys):
    monkeypatch.setattr(publish, "send_daily", MagicMock(side_effect=publish.SendError("no luck")))
    with pytest.raises(SystemExit) as e:
        publish.main()
    assert e.value.code == 1
    assert "::error::" in capsys.readouterr().out


def test_workflow_emails_after_deploy_but_not_on_rebuilds():
    yaml = pytest.importorskip("yaml")
    with open(os.path.join(ROOT, ".github", "workflows", "digest.yml"), encoding="utf-8") as fh:
        wf = yaml.safe_load(fh)
    steps = wf["jobs"]["build-and-deploy"]["steps"]
    names = [s.get("name", "") for s in steps]
    send = next(s for s in steps if s.get("run") == "python -m src.publish")
    assert steps.index(send) > names.index("Deploy to Cloudflare Pages")
    assert "!inputs.rerender" in send["if"]
    assert {"RESEND_API_KEY", "RESEND_SEGMENT_ID", "RESEND_FROM", "SITE_URL"} <= set(send["env"])
    assert wf["concurrency"]["cancel-in-progress"] is False     # overlapping runs could both send


def test_pipeline_itself_no_longer_sends_email():
    assert not hasattr(run, "publish")
