import os
import sys
import json
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src import sites, fetch, dedup, enrich, summarize, render, fx, fuel, embed
import logging

from src.config import CATEGORIES, env_int, log

OUT_DIR = os.getenv("OUT_DIR") or "public"


def load_seen(path):
    if not os.path.exists(path):
        return set()
    try:
        with open(path, encoding="utf-8") as fh:
            return set(json.load(fh))
    except Exception as e:
        log.warning(f"[run] WARNING: could not read published.json ({e}); starting empty")
        return set()


def save_seen(path, seen):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sorted(seen), fh, indent=2)


def inject_tech(top, stories, limit=3, tech_sources=frozenset({"TechCabal"})):
    """Make sure tech outlets are represented: swap up to `limit` tech stories into the tail."""
    candidates = sorted((s for s in stories if tech_sources & set(s["sources"])),
                        key=lambda x: x["published"], reverse=True)
    existing = {s["link"] for s in top}
    extra = []
    for tc in candidates:
        if tc["link"] not in existing and len(extra) < limit:
            extra.append(tc)
            existing.add(tc["link"])
    if extra:
        top = top[:len(top) - len(extra)] + extra
    return top, len(extra)


def filter_quality(items, min_relevance):
    """Drop clickbait and stories with little Nigerian relevance; strip scoring fields."""
    kept = [it for it in items
            if not it.get("clickbait") and it.get("relevance", 10) >= min_relevance]
    dropped = len(items) - len(kept)
    # never filter down to nothing: if the model was over-harsh, keep the originals
    if len(kept) < max(3, len(items) // 3):
        log.info(f"[run] quality filter too aggressive ({len(kept)}/{len(items)}); keeping all")
        kept = list(items)
        dropped = 0
    for it in kept:
        it.pop("relevance", None)
        it.pop("clickbait", None)
    return kept, dropped


def drop_near_duplicates(items, min_shared=3, min_jaccard=0.25, vectors=None):
    """Drop later stories that cover the same event as an earlier (higher-ranked) one.

    Headline-level dedup misses follow-ups such as "X appears in court" vs "AGF
    intervenes in X trial"; here we compare the finished titles with a looser rule
    that still needs several shared distinctive words.
    """
    kept, kept_tokens, kept_vecs = [], [], []
    thr = embed.threshold()
    for n, it in enumerate(items):
        toks = dedup._tokens(it.get("title", ""))
        vec = vectors[n] if (vectors and n < len(vectors)) else None
        dup = any(len(toks & k) >= min_shared and dedup._sim(toks, k) >= min_jaccard for k in kept_tokens)
        if not dup and vec is not None:
            dup = any(embed.cosine(vec, kv) >= thr for kv in kept_vecs)
        if not dup:
            kept.append(it)
            kept_tokens.append(toks)
            if vec is not None:
                kept_vecs.append(vec)
    return kept


def merge_same_event(items, groups):
    """Keep one report per event, at the best rank any of its reports had.

    `groups` is [(positions, position to keep)]. The other reports' links go in `_also`
    so they can be remembered and not come back as news the next day.
    """
    out = list(items)
    for members, keep in groups:
        kept = items[keep]
        kept["sources"] = sorted({s for n in members for s in items[n]["sources"]})
        kept["_also"] = [items[n]["link"] for n in members if n != keep]
        for n in members:
            out[n] = None
        out[members[0]] = kept
    return [it for it in out if it is not None]


def balance(items, cap, per_cat):
    """Round-robin across categories with a hard per-category cap (no backfill by design)."""
    balanced, links = [], set()
    counts = {c: 0 for c in CATEGORIES}
    while len(balanced) < cap:
        added = False
        for cat in CATEGORIES:
            if len(balanced) >= cap:
                break
            for it in items:
                link = it.get("link")
                if (it.get("category", "National") == cat
                        and link not in links and counts[cat] < per_cat):
                    balanced.append(it)
                    links.add(link)
                    counts[cat] += 1
                    added = True
                    break
        if not added:
            break
    return balanced, counts


def rerender(out_path, site_only=False):
    """Rebuild every page from the saved digest JSON files (no fetching, no LLM).

    Used to roll out template/SEO changes immediately instead of waiting for the
    next daily run. Dates are rendered oldest to newest so the last one wins index.html.
    With site_only, rebuild just the generated site files (homepage, feed, sitemap, ...)
    from the latest digest and leave the saved per-day pages untouched.
    """
    ddir = os.path.join(out_path, "digests")
    dates = sorted(f[:-5] for f in os.listdir(ddir) if f.endswith(".json")) if os.path.isdir(ddir) else []
    if not dates:
        log.warning("[run] nothing to re-render: no digest JSON files found")
        return 0
    if site_only:
        dates = dates[-1:]
    for d in dates:
        with open(os.path.join(ddir, f"{d}.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        rates = dict(data.get("fx") or {})
        if d == dates[-1]:
            # show the currently saved fuel prices on the latest page
            rates["fuel"] = fuel.get_prices()
        render.render_all(data.get("items", []), d, out_path, fx=rates, write_digest=not site_only)
    log.info(f"[run] re-rendered {len(dates)} digests (latest {dates[-1]})")
    return len(dates)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_path = os.path.join(base, OUT_DIR)
    if os.getenv("RERENDER_ONLY"):
        rerender(out_path)
        return
    digest_file = os.path.join(out_path, "digests", f"{date_str}.html")

    # skip if today's digest already exists (avoid overwriting / repeats)
    if os.path.exists(digest_file) and not os.getenv("FORCE_RUN"):
        log.info(f"[run] digest for {date_str} already exists; skipping. Set FORCE_RUN=1 to override.")
        # the workflow deploys public/ after every run and a fresh checkout only has the
        # saved digests, so the other site files must be rebuilt or the deploy removes them
        rerender(out_path, site_only=True)
        return

    log.info("[run] fetching feeds...")
    items = fetch.fetch_all(sites.SOURCES)
    log.info(f"[run] fetched {len(items)} raw items")
    stories = dedup.dedup(items)
    log.info(f"[run] {len(stories)} unique stories")
    vecs = embed.embed_texts([s["title"] for s in stories])
    if vecs:
        n0 = len(stories)
        stories = dedup.merge_stories(stories, embed.group_similar(vecs))
        log.info(f"[run] semantic dedup merged {n0 - len(stories)} stories; {len(stories)} remain")

    # filter out stories already published on previous days
    seen_path = os.getenv("PUBLISHED_FILE") or os.path.join(base, "published.json")
    seen = load_seen(seen_path)
    seen_norm = {dedup.normalize_url(u) for u in seen}
    before = len(stories)
    stories = [s for s in stories if dedup.normalize_url(s.get("link")) not in seen_norm]
    log.info(f"[run] filtered {before - len(stories)} already-published stories; {len(stories)} remain")

    top = dedup.rank(stories, top_n=env_int("TOP_N", 24))
    top, injected = inject_tech(top, stories)
    log.info(f"[run] top {len(top)} selected (injected {injected} tech)")

    for s, text in zip(top, enrich.fetch_many([s["link"] for s in top]), strict=False):
        s["article_text"] = text

    summarized = summarize.summarize(top)
    # only LLM results carry a relevance score; snippet fallbacks have no real category either
    llm_ok = any("relevance" in it for it in summarized)

    summarized, dropped = filter_quality(summarized, env_int("MIN_RELEVANCE", 4))
    log.info(f"[run] quality filter dropped {dropped} stories")

    if llm_ok:
        groups = summarize.find_same_event(summarized)
        for members, keep in groups:
            log.info(f"[run] same event: kept {summarized[keep]['title']!r}, dropped "
                     f"{[summarized[n]['title'] for n in members if n != keep]}")
        summarized = merge_same_event(summarized, groups)

    before = len(summarized)
    vecs = embed.embed_texts([f"{it.get('title', '')}. {it.get('summary', '')}" for it in summarized])
    summarized = drop_near_duplicates(summarized, vectors=vecs)
    log.info(f"[run] dropped {before - len(summarized)} near-duplicate stories")

    size = env_int("DIGEST_SIZE", 15)
    # without the LLM nearly everything is "National", so the category cap would gut the digest
    per_cat = env_int("MAX_PER_CATEGORY", 3) if llm_ok else size
    summarized, counts = balance(summarized, size, per_cat)
    log.info(f"[run] balanced to {len(summarized)} items: { {c: n for c, n in counts.items() if n} }")

    also_links = [link for it in summarized for link in it.pop("_also", [])]

    # fail before writing anything: the live site stays as is and the backup run can retry
    minimum = env_int("MIN_DIGEST_STORIES", 5)
    if len(summarized) < minimum:
        log.error(f"[run] only {len(summarized)} stories (minimum {minimum}); not publishing")
        sys.exit(1)

    rates = fx.get_rates()
    fuel.refresh_live()
    rates["fuel"] = fuel.get_prices()
    log.info(f"[run] fx: {rates}")

    render.render_all(summarized, date_str, out_path, fx=rates)
    log.info(f"[run] rendered to {out_path}")

    # record published links only after a successful render, so a crash
    # earlier in the run does not permanently burn these stories
    new_links = [it.get("link") for it in summarized if it.get("link")] + also_links
    seen.update(new_links)
    try:
        save_seen(seen_path, seen)
        log.info(f"[run] recorded {len(new_links)} new links in published.json")
    except Exception as e:
        log.warning(f"[run] could not save published.json: {e}")

    log.info("[run] done")


if __name__ == "__main__":
    main()
