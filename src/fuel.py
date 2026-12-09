"""Fuel (petrol/diesel) pump prices in NGN per litre.

There is no reliable free API for Nigerian pump prices, so values are
maintained by hand in data/fuel.json (or via FUEL_PETROL_NGN / FUEL_DIESEL_NGN /
FUEL_UPDATED env vars, which take precedence). Prices older than
FUEL_MAX_AGE_DAYS (default 45) are hidden rather than shown stale.
"""
import json
import os
from datetime import date

from src.config import log

DEFAULT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fuel.json")


def _num(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 100000 else None


def get_prices(today=None):
    """Return {"petrol", "diesel", "updated", "source"} or {} when unavailable/stale."""
    data = {}
    path = os.getenv("FUEL_FILE", DEFAULT_FILE)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning(f"[fuel] could not read {path}: {e}")
    if not isinstance(data, dict):
        data = {}

    petrol = _num(os.getenv("FUEL_PETROL_NGN") or data.get("petrol"))
    diesel = _num(os.getenv("FUEL_DIESEL_NGN") or data.get("diesel"))
    updated = os.getenv("FUEL_UPDATED") or data.get("updated")
    if not (petrol or diesel):
        return {}
    try:
        age = ((today or date.today()) - date.fromisoformat(str(updated))).days
    except ValueError:
        log.warning("[fuel] missing/invalid 'updated' date (use YYYY-MM-DD); hiding fuel prices")
        return {}
    if age > int(os.getenv("FUEL_MAX_AGE_DAYS", "45")):
        log.warning(f"[fuel] prices are {age} days old; hiding")
        return {}
    return {"petrol": petrol, "diesel": diesel, "updated": str(updated),
            "source": str(data.get("source") or "")[:80]}
