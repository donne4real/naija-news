"""Shared constants and environment helpers."""
import logging
import os
import time

import requests

CATEGORIES = ["Politics", "National", "Sports", "Business", "Technology", "Entertainment", "Other"]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


log = logging.getLogger("naija")


def site_url():
    return (os.getenv("SITE_URL") or "https://naija-news.pages.dev").rstrip("/")


def env_int(name, default):
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return int(default)


def env_float(name, default):
    try:
        return float(os.getenv(name) or default)
    except ValueError:
        return float(default)


def get_with_retry(url, attempts=3, timeout=20, backoff=1.5):
    """GET with retries on timeouts, connection errors, 429 and 5xx."""
    last = None
    for i in range(attempts):
        try:
            r = requests.get(url, timeout=timeout, headers={"User-Agent": UA})
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as e:
            last = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status is not None and status < 500 and status != 429:
                raise  # 4xx other than 429: retrying won't help
            if i < attempts - 1:
                time.sleep(backoff ** i)
    raise last
