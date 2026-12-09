import os
import sys
import json
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src import sites, fetch, dedup, enrich, summarize, render, publish, fx

OUT_DIR = os.getenv("OUT_DIR") or "public"


def main():
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_path = os.path.join(base, OUT_DIR)
    digest_file = os.path.join(out_path, "digests", f"{date_str}.html")

    # skip if today's digest already exists (avoid overwriting / repeats)
    if os.path.exists(digest_file) and not os.getenv("FORCE_RUN"):
        print(f"[run] digest for {date_str} already exists; skipping. Set FORCE_RUN=1 to override.")
        return

    print("[run] fetching feeds...")
    items = fetch.fetch_all(sites.SOURCES)
    print(f"[run] fetched {len(items)} raw items")
    stories = dedup.dedup(items)
    print(f"[run] {len(stories)} unique stories")

    # filter out stories already published on previous days
    seen_path = os.path.join(base, "published.json")
    seen = set()
    if os.path.exists(seen_path):
        try:
            with open(seen_path, encoding="utf-8") as fh:
                seen = set(json.load(fh))
        except Exception as e:
            print(f"[run] WARNING: could not read published.json ({e}); starting empty")
            seen = set()
    seen_norm = {dedup.normalize_url(u) for u in seen}
    before = len(stories)
    stories = [s for s in stories if dedup.normalize_url(s.get("link")) not in seen_norm]
    print(f"[run] filtered {before - len(stories)} already-published stories; {len(stories)} remain")

    top = dedup.rank(stories, top_n=int(os.getenv("TOP_N") or "24"))
    # ensure tech sources represented
    tech_sources = {"TechCabal"}
    tech_candidates = [s for s in stories if tech_sources & set(s["sources"])]
    tech_candidates.sort(key=lambda x: x["published"], reverse=True)
    # inject up to 3 tech stories if not already present
    existing_links = {s["link"] for s in top}
    injected = 0
    tech_to_inject = []
    for tc in tech_candidates:
        if tc["link"] not in existing_links and len(tech_to_inject) < 3:
            tech_to_inject.append(tc)
            existing_links.add(tc["link"])
    if tech_to_inject:
        top = top[:len(top) - len(tech_to_inject)] + tech_to_inject
        injected = len(tech_to_inject)
    print(f"[run] top {len(top)} selected (injected {injected} tech)")

    for s in top:
        s["article_text"] = enrich.fetch_article_text(s["link"])

    summarized = summarize.summarize(top)

    # TechCabal stories are technology coverage; keep them out of Business/Other buckets
    for it in summarized:
        if "TechCabal" in (it.get("sources") or []) and it.get("category") != "Technology":
            it["category"] = "Technology"

    cap = int(os.getenv("DIGEST_SIZE") or "15")
    cats = ["Politics", "National", "Sports", "Business", "Technology", "Other"]
    balanced = []
    counts = {c: 0 for c in cats}
    balanced_links = set()
    per_cat = int(os.getenv('MAX_PER_CATEGORY') or "3")
    # round-robin selection with a hard per-category cap so no single
    # category (e.g. Politics) can dominate the final digest
    while len(balanced) < cap:
        added = False
        for cat in cats:
            if len(balanced) >= cap:
                break
            for it in summarized:
                link = it.get("link")
                if (it.get("category", "National") == cat
                        and link not in balanced_links
                        and counts.get(cat, 0) < per_cat):
                    balanced.append(it)
                    balanced_links.add(link)
                    counts[cat] = counts.get(cat, 0) + 1
                    added = True
                    break
        if not added:
            break
    summarized = balanced
    print(f"[run] balanced to {len(summarized)} items: { {c:counts[c] for c in cats} }")

    rates = fx.get_rates()
    print(f"[run] fx: {rates}")

    render.render_all(summarized, date_str, out_path, fx=rates)
    print(f"[run] rendered to {out_path}")

    # record published links only after a successful render, so a crash
    # earlier in the run does not permanently burn these stories
    new_links = [it.get("link") for it in summarized if it.get("link")]
    seen.update(new_links)
    try:
        with open(seen_path, "w", encoding="utf-8") as fh:
            json.dump(sorted(seen), fh, indent=2)
        print(f"[run] recorded {len(new_links)} new links in published.json")
    except Exception as e:
        print(f"[run] could not save published.json: {e}")

    publish.publish_all(summarized, date_str, fx=rates)
    print("[run] done")


if __name__ == "__main__":
    main()
