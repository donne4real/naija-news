import pytest


@pytest.fixture(autouse=True)
def _no_network_embeddings(monkeypatch):
    """Keep tests offline: semantic dedup is only exercised by tests that opt in."""
    monkeypatch.setenv("SEMANTIC_DEDUP", "0")


@pytest.fixture(autouse=True)
def _no_live_fuel(monkeypatch):
    """Keep tests offline and away from data/fuel.json: live prices are opt-in per test."""
    monkeypatch.setenv("FUEL_LIVE", "0")
