"""Daily email newsletter, sent as a Resend broadcast.

Run as `python -m src.publish` after the site is deployed. Needs RESEND_API_KEY (full
access), RESEND_SEGMENT_ID and RESEND_FROM; does nothing when RESEND_API_KEY is unset.
"""
import html
import json
import logging
import os
import sys
from datetime import datetime, timezone

import httpx

from src.config import log, CATEGORIES, site_url


API = "https://api.resend.com/broadcasts"


def _group(items):
    g = {c: [] for c in CATEGORIES}
    for it in items:
        cat = it.get("category", "National")
        if cat not in g:
            cat = "National"
        g[cat].append(it)
    return g


def _e(v):
    # "{{{" would be read as a Resend placeholder inside third-party text
    return html.escape(str(v or ""), quote=True).replace("{", "&#123;")


def _safe_url(u):
    u = str(u or "")
    return u if u.lower().startswith(("http://", "https://")) else "#"


def _build_html(items, date_str, fx):
    parts = []
    parts.append("<div style='font-family:system-ui,Arial,sans-serif;max-width:640px;margin:0 auto;padding:20px;color:#222'>")
    parts.append("<h1 style='color:#008751'>🇳🇬 Naija News Digest</h1>")
    parts.append(f"<p style='color:#666'>{date_str} &middot; Top stories by category</p>")

    if fx and fx.get("usd"):
        parts.append("<div style='background:#fff;border:1px solid #eee;border-radius:8px;padding:10px 14px;margin:12px 0;font-size:14px'>")
        parts.append(f"<b style='color:#008751'>USD/NGN:</b> {fx['usd']:.2f} &nbsp; ")
        if fx.get("gbp"):
            parts.append(f"<b style='color:#008751'>GBP/NGN:</b> {fx['gbp']:.2f} &nbsp; ")
        if fx.get("eur"):
            parts.append(f"<b style='color:#008751'>EUR/NGN:</b> {fx['eur']:.2f}")
        parts.append("</div>")

    fuel = (fx or {}).get("fuel") or {}
    if fuel:
        bits = []
        if fuel.get("petrol"):
            bits.append(f"Petrol ₦{fuel['petrol']:,.0f}")
        if fuel.get("diesel"):
            bits.append(f"Diesel ₦{fuel['diesel']:,.0f}")
        source = f" · {_e(fuel['source'])}" if fuel.get("source") else ""
        parts.append("<p style='font-size:13px;color:#444;margin:4px 0 12px'>⛽ <b style='color:#008751'>Fuel/litre:</b> "
                     f"{' &nbsp; '.join(bits)} <span style='color:#888'>(as of {_e(fuel.get('updated'))}{source})</span></p>")

    g = _group(items)
    for cat in CATEGORIES:
        if not g[cat]:
            continue
        parts.append(f"<h2 style='color:#008751;border-bottom:2px solid #008751;padding-bottom:4px'>{cat}</h2>")
        for it in g[cat]:
            parts.append("<div style='background:#fff;border:1px solid #eee;border-radius:8px;padding:14px;margin:10px 0'>")
            parts.append(f"<h3 style='margin:0 0 6px;font-size:16px'>{_e(it['title'])}</h3>")
            parts.append(f"<div style='font-size:12px;color:#888;margin-bottom:8px'>{_e(', '.join(it['sources']))}</div>")
            parts.append(f"<p style='line-height:1.6;margin:6px 0'>{_e(it['summary'])}</p>")
            if it.get("why"):
                parts.append(f"<div style='background:#eaf5ef;padding:8px 12px;border-left:4px solid #FFC107;margin:8px 0;font-size:14px'><b>Why it matters:</b> {_e(it['why'])}</div>")
            parts.append(f"<p style='margin:6px 0'><a href='{_e(_safe_url(it['link']))}' style='color:#008751'>Read original →</a></p>")
            parts.append("</div>")

    parts.append(f"<p style='font-size:12px;color:#888;margin-top:20px'>Naija News Digest · Automated daily roundup · <a href='{_e(site_url())}' style='color:#888'>Read online</a>. "
                 "Summaries are AI-generated; always check the original story. "
                 "<a href='{{{RESEND_UNSUBSCRIBE_URL}}}' style='color:#888'>Unsubscribe</a>.</p>")
    parts.append("</div>")
    return "\n".join(parts)


class SendError(Exception):
    """The newsletter was not (or may not have been) sent; the message says why."""


def _settings():
    """Return (api_key, segment_id, sender), or None when email is not set up."""
    key, segment, sender = (os.getenv(n, "").strip() for n in ("RESEND_API_KEY", "RESEND_SEGMENT_ID", "RESEND_FROM"))
    if not key:
        return None
    for name, value in (("RESEND_SEGMENT_ID", segment), ("RESEND_FROM", sender)):
        if not value:
            raise SendError(f"{name} is not set")
    if segment.startswith("re_"):
        raise SendError("RESEND_SEGMENT_ID holds an API key; use the ID of the segment from Resend -> Audience -> Segments")
    return key, segment, sender


def _call(method, key, **kw):
    try:
        r = method(API, headers={"Authorization": f"Bearer {key}"}, timeout=30, **kw)
    except httpx.HTTPError as e:
        raise SendError(f"could not reach Resend: {type(e).__name__}") from e
    if r.is_error:
        raise SendError(f"Resend answered HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def send_daily(date_str, out_dir="public"):
    """Send the saved digest for date_str to the Resend segment. Returns True if it was sent now.

    Resend's own list of broadcasts is the record of what went out, so any later run can
    safely call this again: it sends only if the day's digest has not been sent yet.
    """
    settings = _settings()
    if not settings:
        log.info("[publish] email is not set up (no RESEND_API_KEY)")
        return False
    path = os.path.join(out_dir, "digests", f"{date_str}.json")
    if not os.path.exists(path):
        log.info(f"[publish] no digest for {date_str}; nothing to send")
        return False
    with open(path, encoding="utf-8") as fh:
        digest = json.load(fh)
    key, segment, sender = settings

    name = f"Naija News Digest {date_str}"
    # newest first, so today's broadcast is always within the first page
    earlier = [b for b in _call(httpx.get, key, params={"limit": 100}).get("data", []) if b.get("name") == name]
    if any(b.get("status") == "draft" for b in earlier):
        raise SendError(f"'{name}' exists in Resend as an unsent draft; send or delete it there")
    if earlier:
        log.info(f"[publish] '{name}' was already sent")
        return False
    # no retry: after a timeout it may have gone out, and the next run checks before sending
    _call(httpx.post, key, json={
        "name": name, "segment_id": segment, "from": sender, "send": True,
        "subject": f"Naija News Digest — {date_str}",
        "html": _build_html(digest.get("items", []), date_str, digest.get("fx")),
    })
    log.info(f"[publish] sent '{name}'")
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        send_daily(datetime.now(timezone.utc).strftime("%Y-%m-%d"), os.getenv("OUT_DIR") or "public")
    except SendError as e:
        # fails the workflow step, so GitHub emails the owner; the site is already deployed
        print(f"::error::Newsletter not sent: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
