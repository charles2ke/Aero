import pytest

from aero import policy


@pytest.fixture(autouse=True)
def retry_waits(monkeypatch):
    """Record the waits between retries instead of sleeping through them."""
    waits = []
    monkeypatch.setattr(policy, "_sleep", waits.append)
    return waits
