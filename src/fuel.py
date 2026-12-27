"""Fuel (petrol/diesel) pump prices in NGN per litre.

Prices live in data/fuel.json. The daily run calls refresh_live(), which updates the
petrol price there from recent public reports on FuelTracker.ng; when that is not
possible the saved price stays. The file can also be edited by hand, and the
FUEL_PETROL_NGN / FUEL_DIESEL_NGN / FUEL_UPDATED env vars take precedence over it.
Prices older than FUEL_MAX_AGE_DAYS (default 45) are hidden rather than shown stale.
"""
import json
import os
from datetime import date, timedelta
from statistics import median

import httpx

from src.config import log

DEFAULT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fuel.json")


# The public data behind FuelTracker's "Export CSV" button (not a documented API, so it may change).
LIVE_URL = "https://firestore.googleapis.com/v1/projects/fuelwatch-nigeria/databases/(default)/documents:runQuery"
LIVE_DAYS = 14
LIVE_RANGE = (800, 2200)    # NGN/litre; FuelTracker's own plausibility range for petrol
LIVE_MIN_REPORTS = 8
LIVE_MIN_STATES = 4
LIVE_MAX_JUMP = 0.25        # a bigger change than this needs a human look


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


def _live_reports(today):
    """Plausible petrol reports from the last LIVE_DAYS days as (price, state) pairs."""
    since = f"{today - timedelta(days=LIVE_DAYS)}T00:00:00Z"
    query = {"structuredQuery": {
        "from": [{"collectionId": "prices"}],
        "select": {"fields": [{"fieldPath": f} for f in ("fuelType", "price", "state")]},
        "where": {"fieldFilter": {"field": {"fieldPath": "timestamp"}, "op": "GREATER_THAN_OR_EQUAL",
                                  "value": {"timestampValue": since}}},
        "orderBy": [{"field": {"fieldPath": "timestamp"}, "direction": "DESCENDING"}],
        "limit": 500,
    }}
    r = httpx.post(LIVE_URL, json=query, timeout=20)
    r.raise_for_status()
    reports = []
    for row in r.json():
        fields = {k: next(iter(v.values()), None) for k, v in row.get("document", {}).get("fields", {}).items()}
        price = _num(fields.get("price"))
        if str(fields.get("fuelType")).startswith("PMS") and price and LIVE_RANGE[0] <= price <= LIVE_RANGE[1]:
            reports.append((price, fields.get("state")))
    return reports


def refresh_live(today=None):
    """Update the saved petrol price from recent public reports; on any doubt keep what is saved."""
    if os.getenv("FUEL_LIVE") == "0" or os.getenv("FUEL_PETROL_NGN"):
        return
    today = today or date.today()
    try:
        reports = _live_reports(today)
    except Exception as e:
        log.warning(f"[fuel] live prices unavailable, keeping saved price: {type(e).__name__}: {e}")
        return
    states = {s for _, s in reports if s}
    if len(reports) < LIVE_MIN_REPORTS or len(states) < LIVE_MIN_STATES:
        log.info(f"[fuel] only {len(reports)} reports from {len(states)} states; keeping saved price")
        return
    price = round(median(p for p, _ in reports))
    saved = get_prices(today).get("petrol")     # None once expired, so an old price cannot block updates
    if saved and abs(price - saved) / saved > LIVE_MAX_JUMP:
        # GitHub shows ::warning:: lines on the run page
        print(f"::warning::Petrol price moved from {saved:.0f} to {price}; keeping the saved price. Check data/fuel.json.")
        return
    # diesel is dropped: it has too few reports, and an older manual value must not get today's date
    data = {"petrol": price, "diesel": None, "updated": today.isoformat(),
            "source": f"median of {len(reports)} public reports, FuelTracker.ng"}
    with open(os.getenv("FUEL_FILE", DEFAULT_FILE), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    log.info(f"[fuel] petrol {price} from {len(reports)} reports in {len(states)} states")
