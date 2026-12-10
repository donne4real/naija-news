import pytest


@pytest.fixture(autouse=True)
def _no_network_embeddings(monkeypatch):
    """Keep tests offline: semantic dedup is only exercised by tests that opt in."""
    monkeypatch.setenv("SEMANTIC_DEDUP", "0")
