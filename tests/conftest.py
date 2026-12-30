"""A small pretend house, in a real Home Assistant test runtime."""

import asyncio
import faulthandler
import gc
import importlib.util
import os
import sys
import threading
from pathlib import Path
from types import ModuleType

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

sys.path.insert(0, str(Path(__file__).parents[1]))

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.house_lookout.const import DOMAIN  # noqa: E402
from custom_components.house_lookout.layout import (  # noqa: E402
    blank_layout,
    known_refs,
    make_ref,
)

KEY = f"{DOMAIN}.layout"
STUCK = 120  # Seconds. No test takes nearly as long, even on a slow computer.


def pytest_configure(config):
    """Keep a way to print that pytest doesn't hold back."""
    config.stuck_output = os.fdopen(os.dup(2), "w")


def _stop_if_stuck(name, finished, output):
    if finished.wait(STUCK):
        return
    print(f"\n\nSTUCK for {STUCK} seconds: {name}", file=output, flush=True)

    def tell(loop):
        for task in asyncio.all_tasks(loop):
            asyncio.print_call_graph(task, file=output)
            print(file=output, flush=True)

    for each in gc.get_objects():
        if isinstance(each, asyncio.BaseEventLoop) and each.is_running():
            each.call_soon_threadsafe(tell, each)
    threading.Event().wait(3)
    faulthandler.dump_traceback(file=output)
    os._exit(3)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    """Time stands still in many tests, so a stuck one would never end by itself."""
    finished = threading.Event()
    watching = (item.nodeid, finished, item.config.stuck_output)
    threading.Thread(target=_stop_if_stuck, args=watching, daemon=True).start()
    try:
        return (yield)
    finally:
        finished.set()


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_adapters():
    """Nothing here uses Bluetooth, and the test package's own version of this can break."""


@pytest.fixture(autouse=True)
def _frontend(monkeypatch, tmp_path_factory):
    """Stand in for Home Assistant's own web pages when they aren't installed here."""
    if importlib.util.find_spec("hass_frontend") is None:
        pages = ModuleType("hass_frontend")
        folder = tmp_path_factory.mktemp("frontend")
        pages.where = lambda: folder
        monkeypatch.setitem(sys.modules, "hass_frontend", pages)


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let Home Assistant load this integration."""


class House:
    """Shortcuts for adding and changing things."""

    def __init__(self, hass, storage):
        self.hass = hass
        self.storage = storage
        self.entities = er.async_get(hass)
        self.areas = ar.async_get(hass)
        self.entry = None

    def add(self, entity_id, state="off", area=None, **options):
        """Register an entity and give it a state."""
        domain, name = entity_id.split(".")
        entry = self.entities.async_get_or_create(
            domain, "test", entity_id, suggested_object_id=name, **options
        )
        assert entry.entity_id == entity_id
        if area:
            entry = self.entities.async_update_entity(entity_id, area_id=area)
        if not entry.disabled:
            self.hass.states.async_set(entity_id, state)
        return entry

    def chosen(self):
        """A layout with a room for each area, and a car if it is there."""
        rooms = {
            "Living Room": [("Corner Lamp", "light.corner_lamp"), ("Fan", "fan.living_room")],
            "Kitchen": [("Strip Light", "switch.kitchen_strip")],
        }
        layout = blank_layout()
        for name, controls in rooms.items():
            area_id = self.areas.async_get_area_by_name(name).id
            layout["rooms"].append(
                {
                    "id": area_id,
                    "name": name,
                    "area_id": area_id,
                    "controls": [
                        {
                            "id": entity_id.split(".")[1],
                            "name": title,
                            "ref": make_ref(self.hass, entity_id),
                            "style": "slider" if entity_id.startswith("fan.") else "toggle",
                        }
                        for title, entity_id in controls
                    ],
                    "known": known_refs(self.hass, area_id),
                }
            )
        if self.hass.states.get("sensor.hatchback_battery"):
            battery = make_ref(self.hass, "sensor.hatchback_battery")
            layout["cars"] = [{"id": "hatchback", "name": "Hatchback", "battery": battery}]
        return layout

    async def start(self, chosen=True):
        """Add House Lookout, with a layout saved earlier unless told otherwise."""
        if chosen and KEY not in self.storage:
            data = {"revision": 1, "layout": self.chosen()}
            self.storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": data}
        self.entry = MockConfigEntry(domain=DOMAIN, title="House Lookout", data={})
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        return self.panel

    @property
    def panel(self):
        return self.entry.runtime_data

    def room(self, name):
        """The live form of a room, as a page gets it."""
        rooms = self.panel.view(True)["layout"]["rooms"]
        return next(room for room in rooms if room["id"] == name)

    def shown(self, name="living_room"):
        return [control["entity"] for control in self.room(name)["controls"]]


@pytest.fixture
async def house(hass, hass_storage):
    """A house with a living room and a kitchen."""
    assert await async_setup_component(hass, "http", {})
    house = House(hass, hass_storage)
    for name in ("Living Room", "Kitchen"):
        house.areas.async_create(name)
    house.add("light.corner_lamp", "on", "living_room")
    house.add("fan.living_room", "off", "living_room")
    house.add("switch.kitchen_strip", "on", "kitchen")
    return house
