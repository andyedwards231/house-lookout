"""An invented home for the settings, presence, watching, history and code tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.house_lookout.settings import check_settings

# The test kit keeps files in memory. These are the real ones, for tests about damage.
_REAL = {
    name: getattr(Store, name) for name in ("_async_load", "_async_write_data", "async_remove")
}
START = "2030-01-10 20:00:00+00:00"


class Home:
    """Adds pretend devices, and moves time along."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass = hass
        self.freezer = freezer
        self.entry = MockConfigEntry(domain="pretend")
        self.entry.add_to_hass(hass)

    @property
    def now(self) -> float:
        return dt_util.utcnow().timestamp()

    def device(self, name: str) -> str:
        return (
            dr.async_get(self.hass)
            .async_get_or_create(
                config_entry_id=self.entry.entry_id, identifiers={("pretend", name)}, name=name
            )
            .id
        )

    def add(
        self, entity_id: str, state: str | None = "off", device: str | None = None, **attributes
    ) -> dict[str, Any]:
        """Register an entity and return a link to it."""
        domain, name = entity_id.split(".")
        entry = er.async_get(self.hass).async_get_or_create(
            domain,
            "pretend",
            name,
            suggested_object_id=name,
            config_entry=self.entry,
            device_id=self.device(device) if device else None,
            original_name=name.replace("_", " ").capitalize(),
        )
        if state is not None:
            self.say(entity_id, state, **attributes)
        return {"id": entry.id, "entity_id": entry.entity_id}

    def say(self, entity_id: str, state: str, **attributes) -> None:
        self.hass.states.async_set(entity_id, state, attributes)

    async def rename(self, old: str, new: str) -> None:
        """Rename as Home Assistant does: the state goes, then comes back."""
        state = self.hass.states.get(old)
        er.async_get(self.hass).async_update_entity(old, new_entity_id=new)
        if state:
            self.hass.states.async_remove(old)
            self.say(new, state.state, **state.attributes)
        await self.hass.async_block_till_done()

    async def wait(self, seconds: float) -> None:
        """Let time pass in small steps, as it does."""
        while seconds > 0:
            step = min(seconds, 15)
            self.freezer.tick(step)
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()
            seconds -= step


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_adapters() -> None:
    """The test kit's own one doesn't work with the installed Bluetooth library."""


@pytest.fixture
def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Home:
    freezer.move_to(START)
    return Home(hass, freezer)


@pytest.fixture
def real_files(hass: HomeAssistant, tmp_path) -> Iterator[Path]:
    """Keep real files, in a folder of the test's own. Gives the storage folder."""
    (tmp_path / ".storage").mkdir()
    with (
        patch.multiple(Store, **_REAL),
        patch.object(hass.config, "config_dir", str(tmp_path)),
    ):
        yield tmp_path / ".storage"


def area(kind: str, name: str = "Place", **more: Any) -> dict[str, Any]:
    return {"id": more.pop("id", name.lower().replace(" ", "_")), "name": name, "kind": kind} | more


def settings(**more: Any) -> dict[str, Any]:
    return check_settings(more)
