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


def test_rerender_shows_current_fuel_on_latest_only(tmp_path, monkeypatch):
    from src import run
    ddir = tmp_path / "digests"
    ddir.mkdir()
    for d in ("2026-12-08", "2026-12-09"):
        (ddir / f"{d}.json").write_text(json.dumps({"date": d, "fx": {"usd": 1500.0}, "items": []}), encoding="utf-8")
    monkeypatch.setattr(run.fuel, "get_prices", lambda: {"petrol": 1260.0, "diesel": None, "updated": "2026-12-09", "source": "x"})
    run.rerender(str(tmp_path))
    assert "Petrol 1,260" in (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Petrol" not in (tmp_path / "digests" / "2026-12-08.html").read_text(encoding="utf-8")
