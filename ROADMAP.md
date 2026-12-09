# Naija News Digest — Roadmap (updated 2026-12-09)

## Done
- [x] MVP pipeline: fetch RSS → dedup → rank → summarize (LLM + fallback) → render HTML/JSON
- [x] Cloudflare Pages deploy and nightly GitHub Actions run (with backup cron) — https://naija-news.pages.dev
- [x] Categories (incl. Entertainment), per-category cap, relevance/clickbait filter
- [x] Archive, search, RSS feed, sitemap, robots, canonical/OG tags, 404 page, dark mode
- [x] Tests + CI (pytest, ruff), Dependabot, retries, parallel fetching
- [x] Fuel-price strip (manual `data/fuel.json`, auto-hides when stale)
- [x] Security pass: escaped search/email output, safe links, per-recipient email

## Next (needs you)
1. **Subscribe flow** — create a Beehiiv (or Resend) audience, then add `BEEHIIV_SUBSCRIBE_URL` (and `BEEHIIV_API_KEY` / `BEEHIIV_PUBLICATION_ID` for sending) as GitHub secrets.
2. **Custom domain** — Cloudflare Pages → Custom domains, then set the `SITE_URL` secret.
3. **Analytics** — enable Cloudflare Web Analytics and set the `CF_ANALYTICS_TOKEN` secret.

## Ideas
- Embedding-based dedup/ranking; "story timeline" for follow-up coverage
- Pidgin / Yoruba summaries; WhatsApp channel broadcast
- Sharded search index (Pagefind) once the archive is large
- One-click unsubscribe with a real subscriber store
