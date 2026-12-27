"""Live petrol price: median of recent public FuelTracker reports, with guards."""
import json
from datetime import date
from unittest.mock import MagicMock

import httpx
import pytest

from src import fuel, publish

TODAY = date(2026, 12, 27)
STATES = ["Lagos", "Kano", "Imo", "Oyo", "Edo"]


def _reports(prices, states=STATES, fuel_type="PMS (Petrol)"):
    return [{"document": {"fields": {"fuelType": {"stringValue": fuel_type}, "price": {"stringValue": str(p)},
                                     "state": {"stringValue": states[i % len(states)]}}}} for i, p in enumerate(prices)]


@pytest.fixture
def live(tmp_path, monkeypatch):
    """Returns run(rows, saved=...) -> contents of fuel.json after a refresh."""
    path = tmp_path / "fuel.json"
    monkeypatch.setenv("FUEL_FILE", str(path))
    for k in ("FUEL_PETROL_NGN", "FUEL_DIESEL_NGN", "FUEL_UPDATED", "FUEL_MAX_AGE_DAYS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FUEL_LIVE", "")          # empty (unset workflow variable) means enabled

    def run(rows, petrol=1200, diesel=None, updated="2026-12-20"):
        path.write_text(json.dumps({"petrol": petrol, "diesel": diesel, "updated": updated, "source": "manual"}), encoding="utf-8")
        resp = MagicMock()
        resp.json.return_value = rows
        run.post = MagicMock(side_effect=rows if isinstance(rows, Exception) else None, return_value=resp)
        monkeypatch.setattr(httpx, "post", run.post)
        fuel.refresh_live(today=TODAY)
        return json.loads(path.read_text(encoding="utf-8"))
    return run


def test_saves_median_with_date_and_attribution(live):
    out = live(_reports([1100, 1120, 1140, 1150, 1150, 1160, 1180, 1200]))
    assert out == {"petrol": 1150, "diesel": None, "updated": "2026-12-27",
                   "source": "median of 8 public reports, FuelTracker.ng"}


def test_ignores_out_of_range_and_unparseable_prices_and_other_fuels(live):
    rows = _reports([1150] * 8 + [50, 90000, "abc"]) + _reports([1500] * 20, fuel_type="AGO (Diesel)") + [{"readTime": "x"}]
    out = live(rows)
    assert out["petrol"] == 1150 and "8 public reports" in out["source"]


@pytest.mark.parametrize("rows", [
    _reports([1150] * 7),                                   # too few reports
    _reports([1150] * 12, states=["Lagos", "Kano", "Imo"]),  # too few states
    [],
    {"error": "denied"},
    httpx.ConnectError("down"),
])
def test_keeps_saved_price_when_live_data_is_missing_or_thin(live, rows):
    assert live(rows)["source"] == "manual"


def test_big_jump_keeps_saved_price_and_warns(live, capsys):
    assert live(_reports([1600] * 10))["petrol"] == 1200
    assert "::warning::" in capsys.readouterr().out


def test_big_jump_is_accepted_when_saved_price_has_expired(live):
    assert live(_reports([1600] * 10), updated="2026-10-01")["petrol"] == 1600


def test_old_diesel_price_is_not_given_a_new_date(live):
    assert live(_reports([1150] * 10), diesel=1500)["diesel"] is None


@pytest.mark.parametrize("name,value", [("FUEL_LIVE", "0"), ("FUEL_PETROL_NGN", "1111")])
def test_no_request_when_disabled_or_overridden(live, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert live(_reports([1150] * 10))["source"] == "manual"
    live.post.assert_not_called()


def test_request_never_asks_for_locations(live):
    live(_reports([1150] * 10))
    fields = live.post.call_args.kwargs["json"]["structuredQuery"]["select"]["fields"]
    assert {f["fieldPath"] for f in fields} == {"fuelType", "price", "state"}


def test_email_names_the_price_source():
    fx = {"fuel": {"petrol": 1150.0, "diesel": None, "updated": "2026-12-27", "source": "median of 8 public reports, FuelTracker.ng"}}
    assert "median of 8 public reports, FuelTracker.ng" in publish._build_html([], "2026-12-27", fx)


def test_workflow_commits_the_saved_price():
    from tests.test_e2e import _commit_script
    assert "data/fuel.json" in _commit_script()
