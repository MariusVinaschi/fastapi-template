import pytest

from scripts.environment import PROVIDER, PROVIDER_KEY


@pytest.fixture(autouse=True)
def under_mise(monkeypatch):
    """Workflow tests run as if mise provided the environment, whatever launched pytest."""
    monkeypatch.setenv(PROVIDER_KEY, PROVIDER)
