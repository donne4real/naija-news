import re
from concurrent.futures import ThreadPoolExecutor

from bs4 import BeautifulSoup

from src.config import log, get_with_retry

# Text that shows up when we were served a bot-wall / paywall instead of the article.
_JUNK_MARKERS = (
    "enable javascript", "subscribe to continue", "subscribe to read",
    "verify you are human", "just a moment", "access denied", "are you a robot",
)


def _looks_blocked(text):
    low = text.lower()
    return len(text) < 200 and any(m in low for m in _JUNK_MARKERS)


def fetch_article_text(url, max_chars=4000):
    if not url:
        return ""
    try:
        r = get_with_retry(url)
    except Exception as e:
        log.warning(f"[enrich] fetch failed {url}: {e}")
        return ""
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    node = soup.find("article") or soup.find("main")
    text = ""
    if node:
        text = node.get_text(" ", strip=True)
    if not text or len(text) < 200:
        for attr in ("description", "og:description", "twitter:description"):
            tag = soup.find("meta", attrs={"name": attr}) or soup.find("meta", attrs={"property": attr})
            if tag and tag.get("content"):
                text = tag["content"]
                break
    if not text or len(text) < 200:
        paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        text = " ".join(paras)
    text = re.sub(r"\s+", " ", text).strip()
    if _looks_blocked(text):
        log.info(f"[enrich] blocked/paywalled page, using snippet: {url}")
        return ""
    return text[:max_chars]


def fetch_many(urls, workers=8):
    """Fetch article text for many URLs concurrently; returns texts in input order."""
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fetch_article_text, urls))
