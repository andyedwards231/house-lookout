"""The rules for a layout, following changes, and saving."""

import copy
from datetime import timedelta

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.house_lookout.const import SECTIONS, SLOTS
from custom_components.house_lookout.layout import (
    LayoutError,
    blank_layout,
    check_layout,
    upgrade_layout,
)
from custom_components.house_lookout.pages import RevisionConflict

from .conftest import KEY


async def settle(hass):
    """Let a burst of registry changes finish."""
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()


def draft(house):
    return copy.deepcopy(house.panel.edit()["layout"])


def room_of(layout, key="living_room"):
    return next(room for room in layout["rooms"] if room["id"] == key)


# ---------- First layout ----------


def test_nothing_is_chosen_at_first():
    layout = blank_layout()
    assert layout["slots"] == dict.fromkeys(SLOTS)
    assert layout["people"] == layout["cars"] == layout["rooms"] == layout["places"] == []
    assert layout["sections"] == [{"key": key, "visible": True} for key in SECTIONS]
    assert layout["theme"] == "home_assistant" and layout["removed"] == []


async def test_a_new_house_starts_blank(hass, house, hass_storage):
    await house.start(chosen=False)
    assert house.panel.layout == blank_layout() and house.panel.revision == 1
    assert hass_storage[KEY]["data"] == {"revision": 1, "layout": blank_layout()}


# ---------- Following changes ----------


async def test_rename_follows(hass, house, hass_storage):
    await house.start()
    house.entities.async_update_entity("light.corner_lamp", new_entity_id="light.renamed_lamp")
    hass.states.async_set("light.renamed_lamp", "on")
    await settle(hass)
    assert "light.renamed_lamp" in house.shown()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=30))
    await hass.async_block_till_done()
    assert "light.renamed_lamp" in str(hass_storage[KEY]["data"])


async def test_rename_while_stopped_follows(hass, house):
    await house.start()
    await hass.config_entries.async_unload(house.entry.entry_id)
    house.entities.async_update_entity("light.corner_lamp", new_entity_id="light.renamed_lamp")
    await hass.config_entries.async_setup(house.entry.entry_id)
    assert "light.renamed_lamp" in house.shown()


async def test_removed_entity_is_hidden_and_reported(hass, house):
    await house.start()
    house.entities.async_remove("light.corner_lamp")
    hass.states.async_remove("light.corner_lamp")
    await settle(hass)
    assert "light.corner_lamp" not in house.shown()
    [problem] = house.panel.edit()["problems"]
    assert problem["entity_id"] == "light.corner_lamp"
    assert (problem["kind"], problem["reason"]) == ("control", "removed")
    assert problem["about"] == {"name": "Corner Lamp", "room": "Living Room"}
    assert house.panel.view(True)["problems"] == 1
    assert "problems" not in house.panel.view(False)
    # Other changes can still be saved while it is missing.
    layout = draft(house)
    layout["theme"] = "dark"
    await house.panel.async_save(house.panel.revision, layout)
    # Added again with the same name, it is picked up again.
    house.add("light.corner_lamp", "on", "living_room")
    await settle(hass)
    assert "light.corner_lamp" in house.shown()
    assert house.panel.edit()["problems"] == []


async def test_disabled_and_unavailable(hass, house):
    await house.start()
    hass.states.async_set("light.corner_lamp", "unavailable")
    await settle(hass)
    assert "light.corner_lamp" in house.shown()  # Offline things stay on the page.
    assert house.panel.edit()["problems"] == []
    house.entities.async_update_entity(
        "light.corner_lamp", disabled_by=er.RegistryEntryDisabler.USER
    )
    await settle(hass)
    assert "light.corner_lamp" not in house.shown()
    assert house.panel.edit()["problems"][0]["reason"] == "disabled"


async def test_entity_outside_the_registry(hass, house):
    hass.states.async_set("sensor.hatchback_battery", "50")
    await house.start()
    assert house.panel.view(True)["layout"]["cars"][0]["battery"] == "sensor.hatchback_battery"
    told = []
    house.panel.async_listen(told.append)
    hass.states.async_remove("sensor.hatchback_battery")
    await settle(hass)
    assert told == [False]
    assert house.panel.view(True)["layout"]["cars"] == []


# ---------- New lights and fans ----------


async def test_new_light_and_fan_appear(hass, house):
    await house.start()
    before = house.shown()
    house.add("light.brand_new", "off", "living_room")
    house.add("fan.brand_new", "off", "living_room")
    await settle(hass)
    assert house.shown() == [*before, "fan.brand_new", "light.brand_new"]
    added = {control["entity"]: control for control in house.room("living_room")["controls"]}
    assert added["light.brand_new"]["light"] and not added["fan.brand_new"]["light"]


async def test_what_is_never_added(hass, house):
    await house.start()
    before = house.shown()
    house.add("light.setting", area="living_room", entity_category=EntityCategory.CONFIG)
    house.add("light.checks", area="living_room", entity_category=EntityCategory.DIAGNOSTIC)
    house.add("light.hidden", area="living_room", hidden_by=er.RegistryEntryHider.USER)
    house.add("light.off", area="living_room", disabled_by=er.RegistryEntryDisabler.USER)
    house.add("light.elsewhere")
    others = ("lock", "siren", "alarm_control_panel", "cover", "valve", "button", "switch")
    for domain in others:
        house.add(f"{domain}.new", area="living_room")
    await settle(hass)
    assert house.shown() == before
    area = next(a for a in house.panel.edit()["areas"] if a["area_id"] == "living_room")
    offered = {item["entity_id"] for item in area["items"]}
    assert offered - set(before) == {"switch.new"}


async def test_lights_there_at_the_start_are_only_suggested(hass, house):
    house.add("light.old_group", "off", "living_room")
    await house.start()
    assert "light.old_group" not in house.shown()
    area = next(a for a in house.panel.edit()["areas"] if a["area_id"] == "living_room")
    assert "light.old_group" in [item["entity_id"] for item in area["items"]]


async def test_area_from_the_device_and_moving_away(hass, house):
    await house.start()
    house.add("light.moving", "off", "living_room")
    await settle(hass)
    assert "light.moving" in house.shown()
    house.entities.async_update_entity("light.moving", area_id="kitchen")
    await settle(hass)
    assert "light.moving" not in house.shown() and "light.moving" in house.shown("kitchen")


@pytest.mark.parametrize("new_first", [False, True])
async def test_removed_by_hand_stays_removed(hass, house, new_first):
    await house.start()
    gone = "light.corner_lamp"
    if new_first:
        gone = "light.brand_new"
        house.add(gone, "off", "living_room")
        await settle(hass)
    layout = draft(house)
    room = room_of(layout)
    room["controls"] = [item for item in room["controls"] if item["ref"]["entity_id"] != gone]
    layout["removed"] = [
        {"id": house.entities.async_get(gone).id, "entity_id": gone}
    ]  # What the Edit page sends.
    await house.panel.async_save(house.panel.revision, layout)
    await settle(hass)
    assert gone not in house.shown()
    house.entities.async_update_entity(gone, new_entity_id="light.other_name", name="Other")
    hass.states.async_set("light.other_name", "on")
    await settle(hass)
    assert "light.other_name" not in house.shown()
    await hass.config_entries.async_reload(house.entry.entry_id)
    assert "light.other_name" not in house.shown()
    # Until somebody puts it back.
    layout = draft(house)
    room_of(layout)["controls"].append(
        {"id": "back", "name": None, "ref": {"id": None, "entity_id": "light.other_name"},
         "style": "toggle", "light": True, "details": []}
    )  # fmt: skip
    await house.panel.async_save(house.panel.revision, layout)
    assert "light.other_name" in house.shown()
    assert house.panel.layout["removed"] == []


# ---------- Saving ----------


async def test_save_survives_a_restart(hass, house, hass_storage):
    await house.start()
    layout = draft(house)
    room_of(layout)["name"] = "  Front   room "
    layout["sections"].reverse()
    layout["sections"][0]["visible"] = False
    revision = await house.panel.async_save(house.panel.revision, layout)
    assert hass_storage[KEY]["data"]["revision"] == revision == 2
    await hass.config_entries.async_reload(house.entry.entry_id)
    view = house.panel.view(True)
    assert view["revision"] == 2 and house.room("living_room")["name"] == "Front room"
    assert view["layout"]["sections"][0] == {"key": "cars", "visible": False}


async def test_stale_save_changes_nothing(house):
    await house.start()
    first, second = draft(house), draft(house)
    room_of(first)["name"], room_of(second)["name"] = "First", "Second"
    revision = house.panel.revision
    await house.panel.async_save(revision, first)
    with pytest.raises(RevisionConflict):
        await house.panel.async_save(revision, second)
    assert house.room("living_room")["name"] == "First"


def _spoil(path, value):
    def change(layout):
        *steps, last = path
        for step in steps:
            layout = layout[step]
        layout[last] = value

    return change


CONTROL = ("rooms", 0, "controls", 0)
BAD = {
    "theme": _spoil(("theme",), "pink"),
    "unknown key": _spoil(("extra",), 1),
    "sections not a list": _spoil(("sections",), {}),
    "section missing": lambda layout: layout["sections"].pop(),
    "section twice": lambda layout: layout["sections"].__setitem__(0, layout["sections"][1]),
    "visible not a truth": _spoil(("sections", 0, "visible"), "yes"),
    "unknown way to show people": _spoil(("household",), "map"),
    "limits upside down": _spoil(("limits",), {"high": 1200, "very_high": 800}),
    "limit not a number": _spoil(("limits", "high"), "800"),
    "limit a truth": _spoil(("limits", "high"), True),
    "limit missing": lambda layout: layout["limits"].pop("high"),
    "rate green above where it is red": _spoil(("rate_limits",), {"low": 30, "high": 10}),
    "rate limit not a number": _spoil(("rate_limits", "low"), "7"),
    "rate limit a truth": _spoil(("rate_limits", "high"), True),
    "rate limit without end": _spoil(("rate_limits", "high"), float("inf")),
    "rate limit missing": lambda layout: layout["rate_limits"].pop("low"),
    "water price of nothing": _spoil(("water_price",), 0),
    "water price not a number": _spoil(("water_price",), "3.85"),
    "water price a truth": _spoil(("water_price",), True),
    "water price without end": _spoil(("water_price",), float("nan")),
    "device without a name": _spoil(
        ("devices",), [{"id": "a", "name": " ", "power": {"id": None, "entity_id": "sensor.a"}}]
    ),
    "device that isn't a sensor": _spoil(
        ("devices",), [{"id": "a", "name": "A", "power": {"id": None, "entity_id": "switch.a"}}]
    ),
    "too many devices": _spoil(
        ("devices",),
        [
            {"id": f"d{i}", "name": "A", "power": {"id": None, "entity_id": "sensor.a"}}
            for i in range(21)
        ],
    ),
    "unknown slot": _spoil(("slots", "lock"), {"id": None, "entity_id": "lock.front"}),
    "wrong kind": _spoil((*CONTROL, "ref"), {"id": None, "entity_id": "lock.front"}),
    "wrong slot kind": _spoil(("slots", "rate"), {"id": None, "entity_id": "light.a"}),
    "bad entity": _spoil((*CONTROL, "ref", "entity_id"), "<script>"),
    "bad style": _spoil((*CONTROL, "style"), "target"),
    "bad id": _spoil((*CONTROL, "id"), "a b"),
    "id with a line end": _spoil((*CONTROL, "id"), "ab\n"),
    "empty room name": _spoil(("rooms", 0, "name"), "  "),
    "long name": _spoil(("rooms", 0, "name"), "x" * 61),
    "not in Home Assistant": _spoil(
        (*CONTROL, "ref"), {"id": None, "entity_id": "light.never_heard_of_it"}
    ),
    "unknown area": _spoil(("rooms", 0, "area_id"), "nowhere"),
    "same room twice": lambda layout: layout["rooms"].append(layout["rooms"][0]),
    "too many rooms": lambda layout: layout.update(
        rooms=[{**layout["rooms"][0], "id": f"r{i}"} for i in range(31)]
    ),
    "ID of another kind": lambda layout: layout["rooms"][0]["controls"][0]["ref"].update(id="LOCK"),
}


@pytest.mark.parametrize("change", BAD.values(), ids=BAD.keys())
async def test_bad_layouts_are_refused(house, change):
    lock = house.add("lock.front", "locked")
    await house.start()
    layout, before = draft(house), copy.deepcopy(house.panel.layout)
    change(layout)
    reference = layout["rooms"][0]["controls"][0]["ref"]
    if reference.get("id") == "LOCK":
        reference["id"] = lock.id
    with pytest.raises(LayoutError):
        await house.panel.async_save(house.panel.revision, layout)
    assert house.panel.layout == before and house.panel.revision == 1


@pytest.mark.parametrize("value", [None, [], "text", 5, {}])
def test_things_that_are_not_layouts(value):
    with pytest.raises(LayoutError):
        check_layout(value)


# ---------- Older and damaged files ----------


async def test_older_file_is_upgraded(hass, house, hass_storage):
    old = house.chosen()
    old["rooms"][0]["name"] = "Kept"
    del old["theme"]
    del old["limits"]
    del old["devices"], old["water_price"], old["rate_limits"], old["slots"]["use_gas"]
    del old["household"]
    old["sections"] = [{"key": "cars", "visible": False}, {"key": "gone", "visible": True}]
    old["slots"] = {"retired": {"id": None, "entity_id": "sensor.x"}}
    hass_storage[KEY] = {"version": 1, "minor_version": 0, "key": KEY, "data": {"layout": old}}
    await house.start()
    layout = house.panel.layout
    assert house.room("living_room")["name"] == "Kept"
    assert layout["sections"][0] == {"key": "cars", "visible": False}
    assert {section["key"] for section in layout["sections"]} == set(SECTIONS)
    assert set(layout["slots"]) == set(SLOTS) and layout["theme"] == "home_assistant"
    assert layout["limits"] == {"high": 800, "very_high": 1200}
    assert layout["devices"] == [] and layout["water_price"] is None
    assert layout["rate_limits"] == {"low": None, "high": None}
    assert layout["slots"]["use_gas"] is None
    assert layout["household"] == "tiles"


def test_the_old_way_to_show_people_becomes_tiles():
    assert upgrade_layout({"household": "groups"})["household"] == "tiles"
    assert upgrade_layout({"household": "clock"})["household"] == "clock"


async def test_choices_are_saved_and_reach_the_page(house):
    await house.start()
    layout = draft(house)
    layout["limits"] = {"high": 1000, "very_high": 3000}
    layout["household"] = "clock"
    await house.panel.async_save(house.panel.revision, layout)
    assert house.panel.view(True)["layout"]["limits"] == {"high": 1000, "very_high": 3000}
    assert house.panel.view(True)["layout"]["household"] == "clock"
    assert blank_layout()["limits"] == {"high": 800, "very_high": 1200}


@pytest.mark.parametrize("data", [{"layout": {"rooms": 5}}, {"layout": None}, [], "x"])
async def test_damaged_file_is_kept_and_replaced(hass, house, hass_storage, data, caplog):
    hass_storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": data}
    await house.start()
    assert house.panel.layout == blank_layout()
    assert hass_storage[f"{KEY}_unusable"]["data"]["layout"] == data
    assert "can't be used" in caplog.text


async def test_devices_follow_a_rename_and_are_missed(hass, house):
    plug = house.add("sensor.plug_power", "40")
    await house.start()
    layout = draft(house)
    layout["devices"] = [
        {"id": "plug", "name": "Plug", "power": {"id": None, "entity_id": plug.entity_id}}
    ]
    layout["water_price"] = 3.85
    layout["rate_limits"] = {"low": -1.5, "high": None}
    await house.panel.async_save(house.panel.revision, layout)
    shown = house.panel.view(True)["layout"]
    assert shown["devices"] == [{"id": "plug", "name": "Plug", "power": "sensor.plug_power"}]
    assert shown["water_price"] == 3.85
    assert shown["rate_limits"] == {"low": -1.5, "high": None}
    registry = er.async_get(hass)
    registry.async_update_entity(plug.entity_id, new_entity_id="sensor.socket_power")
    await settle(hass)
    assert house.panel.view(True)["layout"]["devices"][0]["power"] == "sensor.socket_power"
    registry.async_remove("sensor.socket_power")
    hass.states.async_remove("sensor.socket_power")
    await settle(hass)
    assert house.panel.view(True)["layout"]["devices"] == []
    [problem] = house.panel.edit()["problems"]
    assert (problem["kind"], problem["id"], problem["about"]) == ("device", "plug", {"of": "Plug"})


def test_upgrade_leaves_nonsense_to_the_checker():
    assert upgrade_layout("nonsense") == "nonsense"
