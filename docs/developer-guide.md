# Naija News Digest — Developer guide

Enough detail for a developer (or an AI assistant) to understand, maintain and extend Naija News Digest. The binding design is the roadmap and the source; this guide describes the system **as built**.

## 1. Architecture

```
                  ┌──────────────── GitHub Actions: .github/workflows/digest.yml ────────────────┐
  ~13 RSS feeds ─►│ pipeline (Python)                                                            │
  (Nigerian news) │   fetch.py → dedup.py → (tech injection) → enrich.py → summarize.py →         │
                  │   fx.py → render.py → publish.py                                             │
  LLM (Claude/   │        writes public/ ──► git commit (digests + published.json) ──► push     │
  Gemini) ───────►│        wrangler pages deploy ──► Cloudflare Pages                              │
                  └────────────────────────────────────────────────────────────────────────────────┘
                                                             Cloudflare Pages ──► browser
                                                             Beehiiv ──► subscribers' inboxes
```

- **No server, no database.** The pipeline writes static HTML/JSON files; the site is static.
- **State lives in git.** `public/digests/` and `published.json` are committed daily, so history is versioned.
- **Secrets never reach the browser.** Only the pipeline (in GitHub Actions) holds API keys.

## 2. Repository layout

```
naija-news/
├── .env / .env.example       local keys (git-ignored) / template
├── .github/workflows/
│   └── digest.yml            scheduled pipeline → commit → deploy
├── data/                     (reserved)
├── docs/                     this documentation
├── public/                   generated output (git-ignored except digests/)
│   ├── index.html            latest digest
│   ├── archive.html          list of past digests
│   ├── digest.json           latest digest as JSON
│   └── digests/YYYY-MM-DD.html   one file per day (committed)
├── published.json            set of featured story links (committed, prevents repeats)
├── requirements.txt
├── src/
│   ├── __init__.py
│   ├── sites.py              RSS source list
│   ├── fetch.py              fetch + parse RSS feeds
│   ├── dedup.py              title-similarity clustering + ranking
│   ├── enrich.py             fetch article text from each link
│   ├── summarize.py          LLM summarization + category assignment (provider-agnostic)
│   ├── fx.py                 USD/GBP/EUR → NGN exchange rates
│   ├── render.py             Jinja2 rendering (index, digest, archive)
│   ├── publish.py            daily email via Resend broadcasts (separate step)
│   └── run.py                orchestrator
├── templates/
│   ├── digest.html           per-day digest template
│   ├── index.html            latest digest template
│   └── archive.html          archive index template
└── ROADMAP.md
```

## 3. Data sources

### RSS feeds (`src/sites.py`)
~13 Nigerian news sites. Each entry: `{"name": ..., "url": ...}`. `fetch.py` fetches feeds in parallel (8 threads) with `feedparser` + `requests` and a browser User-Agent. Requests retry with backoff on timeouts, 429 and 5xx (`config.get_with_retry`). Failed feeds are logged and skipped (never fail the run). If a feed ships full article text (`content:encoded`) it is used as the story text. Items with no date are assumed to be 24h old.

### LLM summarization (`src/summarize.py`)
- Provider-agnostic OpenAI-compatible client. Supported: `openai`, `groq`, `openrouter`, `mistral`, `deepseek`, `gemini`, `anthropic`, `together`.
- Resolution order: `LLM_PROVIDER` → env-specific key → generic `LLM_API_KEY` → `LLM_BASE_URL`/`LLM_MODEL` overrides.
- Automatic fallback: primary → `LLM_FALLBACK_PROVIDER` → RSS snippets.
- Anthropic returns JSON wrapped in markdown fences; the code strips them before `json.loads`.
- Prompt asks for `summary`, `why`, `category` (Politics/National/Sports/Business/Technology/Entertainment/Other), `relevance` (0-10 Nigerian relevance) and `clickbait`. Story text is marked as untrusted data in the prompt.
- Responses are validated: malformed items are ignored, missing stories are flagged and retried, categories map through exact match + synonyms (unknown → National). HTTP calls retry on timeouts/429/5xx.
- `CATEGORIES` lives in `src/config.py`.

### Exchange rates (`src/fx.py`)
`https://open.er-api.com/v6/latest/USD` — free, no key. Computes NGN per USD/GBP/EUR.

### Email (`src/publish.py`)
- `python -m src.publish` runs as its own workflow step after the deploy and sends today's saved digest JSON as a Resend broadcast (`POST /broadcasts`, `send: true`) to `RESEND_SEGMENT_ID`.
- Before sending it lists existing broadcasts and stops if one named `Naija News Digest {date}` exists, so reruns never send twice. If that check fails, nothing is sent.
- Any failure exits non-zero, after the site is already live. Rebuild-only runs skip the step. Without `RESEND_API_KEY` it does nothing.

### Signup form (`functions/api/`, `signup/lib.js`)
- Cloudflare Pages Functions, deployed with the site. The homepage shows the form when `TURNSTILE_SITE_KEY` is set, otherwise the `BEEHIIV_SUBSCRIBE_URL` link.
- `POST /api/subscribe` checks Turnstile and emails a signed link that expires in about 48 hours (at most one email per address per hour). It adds nobody.
- `GET /api/confirm` shows a button, since mail scanners open links; `POST /api/confirm` adds the address to the Resend segment, or re-subscribes it.
- The workflow copies the `RESEND_*` and `TURNSTILE_SECRET_KEY` secrets to the Pages project before each deploy.
- Tests: `node --test tests/js/*.test.mjs` (Node 24).

## 4. Pipeline (`src/run.py`)

1. Compute `date_str` (UTC). If `public/digests/{date}.html` exists (and `FORCE_RUN` is unset), only rebuild the generated site files from the latest saved digest, then stop. The workflow deploys `public/` after every run, so these files must always be present.
2. Fetch all RSS feeds → raw items.
3. `dedup.dedup()` clusters by title similarity (Jaccard ≥ `DEDUP_THRESHOLD`, or a headline contained in another: 3+ shared words and ≥80% of the shorter one).
4. Filter out links already in `published.json` (prevents repeats across days). Links are compared in normalised form (`dedup.normalize_url`: no scheme/`www`/query/fragment/trailing slash).
5. `dedup.rank()` scores by `len(sources)*RANK_SOURCE_WEIGHT + recency` (recency window `RANK_RECENCY_HOURS`), takes `TOP_N`.
6. Inject up to 3 TechCabal stories (to guarantee a Technology section).
7. `enrich.fetch_many()` fetches article text for each candidate in parallel; blocked/paywalled pages are detected and fall back to the feed snippet.
8. `summarize.summarize()` calls the LLM; falls back to snippets.
9. `filter_quality()` drops clickbait and stories below `MIN_RELEVANCE` (skipped if it would remove most stories).
10. `balance()` picks round-robin across categories (up to `MAX_PER_CATEGORY` each, total `DIGEST_SIZE`; no backfill past the cap). If every LLM failed, the category cap is lifted. With fewer than `MIN_DIGEST_STORIES` (default 5) the run exits with an error before writing anything.
11. `fx.get_rates()`.
12. `render.render_all()` writes `index.html`, `digests/{date}.html`, `archive.html`, `digest.json`, `feed.xml`, `sitemap.xml`, `robots.txt`, `404.html`, `search.html` and copies `static/` (OG image).
13. Record new links in `published.json` (only after a successful render).
14. Deploy (via workflow) to Cloudflare Pages.
15. Email the digest (via workflow, `python -m src.publish`).

## 5. Dedup & ranking (`src/dedup.py`)

- `_tokens()`: lowercase, strip punctuation, drop stopwords, drop words ≤2 chars.
- `_sim()`: Jaccard similarity of token sets.
- `dedup()`: greedy clustering; an item joins an existing cluster if similarity ≥ threshold; otherwise starts a new cluster. Each cluster tracks sources, snippets, earliest published date.
- `rank()`: score = `len(sources) * source_weight + recency` where recency ∈ [0,1] over `recency_hours`. Sorts descending, returns top N.

## 6. Rendering (`src/render.py`)

- Jinja2 templates in `templates/`.
- `render_all(items, date_str, out_dir, fx)`:
  - Groups items by category in fixed order.
  - Scans `out_dir/digests/` for existing `*.html` to build the archive list.
  - Writes `index.html` (latest), `digests/{date}.html`, `archive.html`, `digest.json`.
- Templates use a Nigerian green/gold theme (`#008751`, `#FFC107`).
- `feed.xml` is a daily-roundup archive feed: one `<item>` per archived digest (newest first), linking to that day's page.

## 7. Configuration (env vars)

See `.env.example`. Key groups:

- **LLM:** `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL`, plus provider-specific keys.
- **Email:** `RESEND_API_KEY`, `RESEND_SEGMENT_ID`, `RESEND_FROM`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY`, `BEEHIIV_SUBSCRIBE_URL` (link shown until Turnstile is set).
- **Cloudflare:** `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `PAGES_PROJECT_NAME`.
- **Tuning:** `DEDUP_THRESHOLD`, `RANK_SOURCE_WEIGHT`, `RANK_RECENCY_HOURS`, `TOP_N`, `DIGEST_SIZE`, `MAX_PER_CATEGORY`, `FEED_CAP`, `MIN_RELEVANCE` (default 4).
- **Site:** `SITE_URL` (used in RSS, sitemap, canonical/OG URLs), `CF_ANALYTICS_TOKEN` (optional Cloudflare Web Analytics beacon; omitted when unset).
- **Control:** `FORCE_RUN`, `OUT_DIR`.

## 8. Deployment

- **Manual (local):** `python3 -m src.run` then `npx wrangler pages deploy public --project-name=naija-news --branch=main`.
- **Automated:** `.github/workflows/digest.yml` runs daily at 01:00 UTC. Steps: install deps → run pipeline → commit digests + `published.json` → deploy to Cloudflare Pages → email the digest.
- Requires GitHub secrets (see Owner's guide §3).
- `permissions: contents: write` is needed for the commit step.

## 9. Security

- `.env` is git-ignored; never commit it.
- Secrets live only in GitHub Actions secrets and your local `.env`.
- The site is static apart from the signup form, which stores nothing itself. Email addresses are held by Resend.

## 10. Testing / dry runs

`RERENDER_ONLY=1 python -m src.run` rebuilds all pages from `public/digests/*.json` without any network use. `tests/test_e2e.py` runs the whole pipeline with mocked feeds/LLM and also executes the workflow's real commit script in a throwaway git repo (needs `pyyaml`, `bash`, `git`).

Automated tests live in `tests/` (`python -m pytest`); CI also runs `ruff check src tests` on every push/PR. Dependabot opens weekly dependency PRs. To dry-run the pipeline safely:
- `python3 -m src.run` — skips if today's digest exists.
- `FORCE_RUN=1 OUT_DIR=/tmp/out python3 -m src.run` — forces a full run into a scratch folder. It never sends email. (It still appends to `published.json`; `git checkout published.json` afterwards.)
- To test email, point `RESEND_SEGMENT_ID` at a segment that holds only your own address, then run the workflow.
- To test the LLM fallback, unset `ANTHROPIC_API_KEY` and set `LLM_PROVIDER=anthropic`.

## 11. Known issues / future work

- Technology section is force-injected from TechCabal; may be thin if TechCabal is down.
- No RSS feed, search, dark mode, or custom domain yet (see `ROADMAP.md`).
- The archive only includes digests committed to git; local runs don't persist unless committed.

## 12. Conventions

- Python 3.11+ (tested on 3.14). Use `python3`, not `python`.
- All paths are relative to the project root; `run.py` inserts the project root into `sys.path`.
- `load_dotenv()` is called in `run.py`; modules read env via `os.getenv`.
- Templates use Jinja2 with autoescape enabled.
- Commits follow conventional-ish messages; the bot commits as `github-actions[bot]`.
