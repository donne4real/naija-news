import json
from datetime import date

from src import fuel, publish, render


def _write(tmp_path, **kw):
    p = tmp_path / "fuel.json"
    p.write_text(json.dumps(kw), encoding="utf-8")
    return str(p)


def test_empty_file_hides_strip(tmp_path, monkeypatch):
    monkeypatch.setenv("FUEL_FILE", _write(tmp_path, petrol=None, diesel=None, updated=None))
    assert fuel.get_prices() == {}


def test_fresh_prices_returned(tmp_path, monkeypatch):
    monkeypatch.setenv("FUEL_FILE", _write(tmp_path, petrol=950, diesel="1200", updated="2026-12-01", source="NBS"))
    out = fuel.get_prices(today=date(2026, 12, 9))
    assert out["petrol"] == 950 and out["diesel"] == 1200 and out["source"] == "NBS"


def test_stale_or_bad_date_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("FUEL_FILE", _write(tmp_path, petrol=950, updated="2026-01-01"))
    assert fuel.get_prices(today=date(2026, 12, 9)) == {}
    monkeypatch.setenv("FUEL_FILE", _write(tmp_path, petrol=950, updated="soon"))
    assert fuel.get_prices() == {}


def test_env_overrides_and_rejects_garbage(tmp_path, monkeypatch):
    monkeypatch.setenv("FUEL_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv("FUEL_PETROL_NGN", "1000")
    monkeypatch.setenv("FUEL_DIESEL_NGN", "abc")
    monkeypatch.setenv("FUEL_UPDATED", "2026-12-08")
    out = fuel.get_prices(today=date(2026, 12, 9))
    assert out["petrol"] == 1000 and out["diesel"] is None


def test_renders_in_page_and_email(tmp_path):
    fx = {"usd": 1500.0, "fuel": {"petrol": 950.0, "diesel": 1200.0, "updated": "2026-12-08", "source": "NBS"}}
    render.render_all([], "2026-12-09", str(tmp_path), fx=fx)
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Petrol 950" in page and "Diesel 1,200" in page
    assert "Fuel/litre" in publish._build_html([], "2026-12-09", fx)
    render.render_all([], "2026-12-09", str(tmp_path / "b"), fx={"usd": 1500.0, "fuel": {}})
    assert "Fuel (" not in (tmp_path / "b" / "index.html").read_text(encoding="utf-8")
