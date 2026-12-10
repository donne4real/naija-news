# Naija News Digest — Roadmap (updated 2026-12-09)

## Done
- [x] MVP pipeline: fetch RSS → dedup → rank → summarize (LLM + fallback) → render HTML/JSON
- [x] Cloudflare Pages deploy and nightly GitHub Actions run (with backup cron) — https://naija-news.pages.dev
- [x] Categories (incl. Entertainment), per-category cap, relevance/clickbait filter
- [x] Archive, search, RSS feed, sitemap, robots, canonical/OG tags, 404 page, dark mode
- [x] Tests + CI (pytest, ruff), Dependabot, retries, parallel fetching
- [x] Semantic (embedding) dedup via Gemini, with word-overlap fallback
- [x] Fuel-price strip (manual `data/fuel.json`, auto-hides when stale)
- [x] Subscribe flow (Beehiiv secrets set, nightly send), custom domain https://news.leyesapps.com, Cloudflare Web Analytics
- [x] Security pass: escaped search/email output, safe links, per-recipient email

## Next (needs you)
1. **Fuel prices** — fill in `data/fuel.json` (petrol, diesel, updated date, source) to turn the strip on.
2. **Search Console** — submit https://news.leyesapps.com/sitemap.xml.

## Ideas
- Embedding-based ranking; "story timeline" for follow-up coverage
- Pidgin / Yoruba summaries; WhatsApp channel broadcast
- Sharded search index (Pagefind) once the archive is large
- One-click unsubscribe with a real subscriber store
