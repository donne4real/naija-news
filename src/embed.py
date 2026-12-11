"""Embedding-based story similarity (optional, falls back silently to word-overlap dedup).

Uses Gemini's OpenAI-compatible embeddings endpoint. Any failure returns None so the
pipeline keeps working with the existing token-based dedup.
Env: GEMINI_API_KEY (required to enable), EMBED_MODEL, EMBED_BASE_URL,
SEMANTIC_THRESHOLD (cosine, default 0.83), SEMANTIC_DEDUP=0 to disable.
"""
import math
import os

import httpx

from src.config import env_float, log

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
MODEL = "gemini-embedding-001"
BATCH = 64


def enabled():
    return os.getenv("SEMANTIC_DEDUP", "1") != "0" and bool(os.getenv("GEMINI_API_KEY"))


def embed_texts(texts):
    """Return a list of vectors (same order as texts) or None on any failure."""
    if not texts or not enabled():
        return None
    url = (os.getenv("EMBED_BASE_URL") or BASE_URL).rstrip("/") + "/embeddings"
    model = os.getenv("EMBED_MODEL") or MODEL
    headers = {"Authorization": f"Bearer {os.environ['GEMINI_API_KEY']}"}
    out = []
    try:
        for i in range(0, len(texts), BATCH):
            chunk = [t[:1000] for t in texts[i:i + BATCH]]
            r = httpx.post(url, headers=headers, json={"model": model, "input": chunk}, timeout=60)
            r.raise_for_status()
            data = r.json()["data"]
            if all("index" in d for d in data):
                data = sorted(data, key=lambda d: d["index"])
            if len(data) != len(chunk):
                raise ValueError("embedding count mismatch")
            out.extend(d["embedding"] for d in data)
    except Exception as e:
        log.warning(f"[embed] failed, using word-overlap dedup only: {type(e).__name__}: {e}")
        return None
    return out


def cosine(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if not na or not nb or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=False)) / (na * nb)


def threshold():
    return env_float("SEMANTIC_THRESHOLD", 0.83)


def group_similar(vectors, thr=None):
    """Greedy grouping: returns group id per vector; an item joins the first earlier group it matches."""
    thr = threshold() if thr is None else thr
    reps, groups = [], []
    for v in vectors:
        gid = next((g for g, r in enumerate(reps) if cosine(v, r) >= thr), None)
        if gid is None:
            reps.append(v)
            gid = len(reps) - 1
        groups.append(gid)
    return groups
