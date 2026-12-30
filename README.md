# Naija News Digest

Daily digest of top Nigerian news: fetches RSS from major outlets, dedups, ranks, summarizes up to 15 (`DIGEST_SIZE`) with an LLM, publishes static HTML/JSON to Cloudflare Pages (and optional email via Resend).

## Run locally
```bash
cd naija-news
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # set LLM_PROVIDER and its key for real summaries
python -m src.run
# open public/index.html
```

Without `LLM_API_KEY` (or provider key), falls back to RSS snippets.

## Switch LLM provider
Set `LLM_PROVIDER` to one of: openai, groq, openrouter, mistral, deepseek, gemini, anthropic, together.
Optionally override `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`. Provider-specific keys are also supported.

## Tuning
- `MIN_RELEVANCE` (default 4): the LLM scores each story 0-10 for Nigerian relevance; lower-scored stories and clickbait are dropped.
- `MIN_DIGEST_STORIES` (default 5): with fewer stories the run fails without publishing, so the live site stays up and the backup run retries.
- `SITE_URL`: public site URL used in the RSS feed, sitemap and canonical links.
- `DIGEST_SIZE`, `MAX_PER_CATEGORY`, `TOP_N`, `FEED_CAP`, `DEDUP_THRESHOLD`, `RANK_*`: see `.env.example`.

## Semantic dedup
With `GEMINI_API_KEY` set, stories are also compared by meaning (Gemini embeddings): near-identical coverage with different wording is merged before ranking, so multi-outlet stories rank higher, and again on the final digest. `SEMANTIC_THRESHOLD` (default 0.83) tunes strictness; `SEMANTIC_DEDUP=0` disables it. If the embeddings call fails, the pipeline silently uses the word-overlap dedup only.

## Fuel-price strip
The daily run sets the petrol price in `data/fuel.json` to the median of the last 14 days of public reports on [FuelTracker.ng](https://fueltracker.ng) (800-2,200 NGN only, at least 8 reports from 4 states). These are crowdsourced, not official, and the site says so. If the data is unavailable or thin, the saved price stays. A move of more than 25% is not applied: the run page shows a warning, and you confirm it by editing the file. Diesel has too few reports to automate.

To set prices by hand, set the repository variable `FUEL_LIVE` to `0` (otherwise the next daily run replaces them) and edit `data/fuel.json` (`petrol`, `diesel` in NGN/litre, `updated` as YYYY-MM-DD, optional `source`). The strip is hidden while values are empty or older than 45 days (`FUEL_MAX_AGE_DAYS`). Env vars `FUEL_PETROL_NGN`, `FUEL_DIESEL_NGN`, `FUEL_UPDATED` override the file.

## Configure GitHub Actions secrets
`LLM_PROVIDER`, `LLM_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `SITE_URL`. Optional: `LLM_MODEL`, `LLM_FALLBACK_PROVIDER`, `GEMINI_API_KEY`, `BEEHIIV_*`, `RESEND_*`, `TURNSTILE_*`, `CF_ANALYTICS_TOKEN`; see `.github/workflows/digest.yml` for the full list.

## Documentation
See `docs/`: [README](docs/README.md) · [User guide](docs/user-guide.md) · [Owner's guide](docs/owner-guide.md) · [Developer guide](docs/developer-guide.md).
