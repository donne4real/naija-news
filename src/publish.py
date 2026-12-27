import os
import html
import httpx

from src.config import log, CATEGORIES, site_url


def _group(items):
    g = {c: [] for c in CATEGORIES}
    for it in items:
        cat = it.get("category", "National")
        if cat not in g:
            cat = "National"
        g[cat].append(it)
    return g


def _e(v):
    return html.escape(str(v or ""), quote=True)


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
                 "Summaries are AI-generated; always check the original story. To unsubscribe, reply with &quot;unsubscribe&quot;.</p>")
    parts.append("</div>")
    return "\n".join(parts)


def _build_text(items, date_str, fx):
    lines = [f"Naija News Digest - {date_str}", ""]
    if fx and fx.get("usd"):
        lines += [f"USD/NGN {fx['usd']:.2f}", ""]
    g = _group(items)
    for cat in CATEGORIES:
        for it in g[cat]:
            lines += [f"[{cat}] {it['title']}", str(it.get("summary") or ""), _safe_url(it.get("link")), ""]
    lines.append("Summaries are AI-generated; check the original story. Reply 'unsubscribe' to stop.")
    return "\n".join(lines)


def send_beehiiv(items, date_str, fx=None):
    api_key = os.getenv("BEEHIIV_API_KEY")
    pub_id = os.getenv("BEEHIIV_PUBLICATION_ID")
    if not api_key or not pub_id:
        return False
    html = _build_html(items, date_str, fx)
    url = f"https://api.beehiiv.com/v2/publications/{pub_id}/posts"
    payload = {
        "title": f"Naija News Digest — {date_str}",
        "subtitle": "Top stories by category",
        "body_content": html,
        "status": "confirmed",
    }
    try:
        r = httpx.post(url, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=payload, timeout=60)
        r.raise_for_status()
        log.info("[publish] beehiiv post created")
        return True
    except Exception as e:
        log.warning(f"[publish] beehiiv failed: {e}")
        try:
            log.info(r.text[:300])
        except Exception:
            pass
        return False


def send_resend(items, date_str, fx=None):
    api_key = os.getenv("RESEND_API_KEY")
    if not api_key:
        return False
    to_raw = os.getenv("RESEND_TO", "")
    recipients = [x.strip() for x in to_raw.split(",") if x.strip()]
    if not recipients:
        return False
    frm = os.getenv("RESEND_FROM", "Naija News <digest@example.com>")
    html = _build_html(items, date_str, fx)
    text = _build_text(items, date_str, fx)
    sent = 0
    # one message per recipient so addresses are never exposed to each other
    for rcpt in recipients:
        try:
            r = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"from": frm, "to": [rcpt], "subject": f"Naija News Digest — {date_str}",
                      "html": html, "text": text},
                timeout=30,
            )
            r.raise_for_status()
            sent += 1
        except Exception as e:
            log.warning(f"[publish] resend failed for one recipient: {e}")
    log.info(f"[publish] resend sent {sent}/{len(recipients)}")
    return sent > 0


def publish_all(items, date_str, fx=None):
    if send_beehiiv(items, date_str, fx=fx):
        return
    if send_resend(items, date_str, fx=fx):
        return
    log.info("[publish] no email provider configured")
