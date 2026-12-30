"""The homepage shows the signup form once Turnstile is set up, and the Beehiiv link until then."""

import os

import pytest

from src import render

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [{"title": "T", "sources": ["A"], "link": "https://x.ng/1", "published": "2026-12-09T01:00:00+00:00",
          "summary": "A summary long enough to display.", "why": "w", "category": "National"}]


def _home(tmp_path):
    render.render_all(ITEMS, "2026-12-09", str(tmp_path))
    return (tmp_path / "index.html").read_text(encoding="utf-8")


def test_form_replaces_beehiiv_link_when_turnstile_is_set_up(tmp_path, monkeypatch):
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "0xSITE")
    monkeypatch.setenv("BEEHIIV_SUBSCRIBE_URL", "https://beehiiv.example/subscribe")
    page = _home(tmp_path)
    assert 'action="/api/subscribe"' in page and 'data-sitekey="0xSITE"' in page
    assert 'type="email"' in page and '<label for="email"' in page and 'aria-live="polite"' in page
    assert 'href="#subscribe"' in page                          # reachable from the top of a long page
    assert "beehiiv.example" not in page


def test_beehiiv_link_stays_until_then(tmp_path, monkeypatch):
    monkeypatch.delenv("TURNSTILE_SITE_KEY", raising=False)
    monkeypatch.setenv("BEEHIIV_SUBSCRIBE_URL", "https://beehiiv.example/subscribe")
    page = _home(tmp_path)
    assert "/api/subscribe" not in page and "challenges.cloudflare.com" not in page
    assert "beehiiv.example" in page


def test_workflow_passes_signup_settings_to_cloudflare_before_deploying():
    yaml = pytest.importorskip("yaml")
    with open(os.path.join(ROOT, ".github", "workflows", "digest.yml"), encoding="utf-8") as fh:
        steps = yaml.safe_load(fh)["jobs"]["build-and-deploy"]["steps"]
    names = [s.get("name", "") for s in steps]
    sync = steps[names.index("Update signup form settings")]
    assert names.index("Update signup form settings") < names.index("Deploy to Cloudflare Pages")
    for name in ("RESEND_API_KEY", "RESEND_SEGMENT_ID", "RESEND_FROM", "TURNSTILE_SECRET_KEY"):
        assert name in sync["env"] and name in sync["run"]
    assert sync["continue-on-error"] is True                     # never blocks the daily digest
    assert "TURNSTILE_SITE_KEY" in steps[names.index("Run digest pipeline")]["env"]
