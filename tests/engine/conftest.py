"""Makes the engine importable as lookout_rules before any test here is read."""

import pretend  # noqa: F401
import pytest


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_adapters():
    """Nothing here needs Home Assistant, so don't set up its test helper for Bluetooth."""
