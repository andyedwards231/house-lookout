"""What an independent test found: each of these once let someone in, or woke somebody for nothing."""

import copy
import json
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.house_lookout.const import DOMAIN

from .conftest import CODE
from .test_life import away, night


async def save(home, change):
    """Save setup with something changed."""
    got = await home.ok("sam", "setup/get")
    settings = copy.deepcopy(got["settings"])
    change(settings)
    await home.ok("sam", "setup/save", revision=got["revision"], settings=settings)


def rename(settings):
    settings["areas"][2]["name"] = "Garden door"


def another_sensor(settings):
    settings["areas"][5]["movement"] += settings["areas"][4]["movement"]


@pytest.mark.parametrize("change", [rename, another_sensor])
async def test_setup_saved_while_a_door_is_open(home, change):
    await home.start()
    home.on("front_contact")
    await home.settle()
    await save(home, change)
    home.off("front_contact")
    await home.settle()
    await away(home)
    assert not [title for title in home.titles if "open" in title]
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry"
    await home.blip("hall")
    await home.wait(46)
    assert home.level == "break_in" and home.called("siren.turn_on", "siren.hall")


async def test_a_door_that_is_really_open_is_said_after_setup_and_after_a_dropout(home):
    await home.start()
    home.on("front_contact")
    await home.settle()
    await save(home, rename)
    await home.ok("sam", "security/mode", mode="night")
    assert home.titles == ["Front door is open"]
    await home.ok("sam", "security/mode", mode="off")
    home.say("binary_sensor.front_contact", "unavailable")
    await home.wait(200)
    home.on("front_contact")
    await home.wait(10)
    home.sent.clear()
    await home.ok("sam", "security/mode", mode="night")
    assert "Front door is open" in home.titles


async def test_a_door_sensor_taken_out_while_open(home):
    await home.start()
    home.on("back_door")
    await home.settle()
    await save(home, lambda settings: settings["areas"][2]["opens"].pop(0))
    await home.ok("sam", "security/mode", mode="night")
    assert home.titles == []


async def test_a_dead_sensor_that_was_replaced(home):
    await home.start()
    home.say("binary_sensor.kitchen", "unavailable")
    await home.wait(200)
    assert home.lookout.page(home.users["sam"])["problems"]
    new = home.ref("binary_sensor.kitchen_new")
    await save(home, lambda settings: settings["areas"][5].update(movement=[new]))
    await away(home)
    page = home.lookout.page(home.users["sam"])
    assert (page["protected"], page["problems"]) == ("full", [])


async def test_many_devices_that_stop_are_one_alert(home):
    await home.start()
    await away(home)
    names = ["drive_person", "hall", "kitchen", "landing", "front_contact"]
    for name in names:
        home.say(f"binary_sensor.{name}", "unavailable")
    await home.wait(220)
    assert len(home.titles) == 1 and home.titles[0].endswith("aren’t working")
    for name in names:
        home.off(name)
        await home.wait(5)
    await home.wait(120)
    assert len(home.titles) == 1


async def test_the_parts_of_a_device_come_back_one_by_one(home):
    drive = home.settings["areas"][0]["people"][0]
    device = er.async_get(home.hass).async_get(drive["entity_id"]).device_id
    entry = er.async_get(home.hass).async_get_or_create(
        "binary_sensor", "pretend", "drive_motion", device_id=device, config_entry=home.devices
    )
    assert dr.async_get(home.hass).async_get(device)
    motion = {"id": entry.id, "entity_id": entry.entity_id}
    home.say(entry.entity_id, "off")
    home.settings["areas"][0]["movement"] = [motion]
    await home.start()
    await away(home)
    home.say(drive["entity_id"], "unavailable")
    home.say(entry.entity_id, "unavailable")
    await home.wait(220)
    assert len(home.titles) == 1
    home.say(drive["entity_id"], "off")
    await home.wait(40)
    home.say(entry.entity_id, "off")
    await home.wait(120)
    assert len(home.titles) == 1 and home.lookout.page(home.users["sam"])["problems"] == []


async def test_a_restart_in_a_countdown_reaches_a_phone_that_starts_late(home):
    await home.start()
    await away(home)
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry"
    home.sent.clear()
    late = home.hass.data.pop("mobile_app")
    await home.restart()
    assert home.level == "urgent" and home.titles == []
    state = home.hass.states.get("event.house_lookout_latest_alert")
    assert state.attributes["event_type"] == "restarted_during"
    home.hass.data["mobile_app"] = late
    await home.during(home.lookout.phones.async_finish(5))
    assert home.titles == ["Home Assistant restarted during an alert"]


async def test_a_code_that_cannot_be_read_is_said(home):
    await home.start()
    await home.unload()
    home.storage[f"{DOMAIN}.code"]["data"] = {"salt": "zz", "hash": "zz"}
    assert await home.hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    found = [each["id"] for each in home.lookout.page(home.users["alex"])["problems"]]
    assert found == ["code"]
    await home.lookout.code.async_set(CODE)
    assert home.lookout.page(home.users["alex"])["problems"] == []


async def test_a_code_file_that_has_gone_is_said(home):
    await home.start()
    await home.wait(30)
    await home.unload()
    del home.storage[f"{DOMAIN}.code"]
    assert await home.hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    assert home.titles == ["Lookout’s code has been lost"]
    assert [e["id"] for e in home.lookout.page(home.users["alex"])["problems"]] == ["code"]


async def test_no_code_was_ever_set(home):
    await home.start(code=False)
    assert home.titles == [] and home.lookout.page(home.users["alex"])["problems"] == []


async def test_lost_memory_turns_it_off_and_tells_the_phones(home):
    await home.start()
    await night(home)
    home.sent.clear()
    await home.unload()
    home.storage[f"{DOMAIN}.memory"]["data"] = {"engine": {"mode": 7}, "memo": {}}
    assert await home.hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    assert home.mode == "off" and home.titles == ["Lookout was turned off"]
    assert home.sent[0]["data"]["push"]["interruption-level"] == "critical"


async def test_night_cannot_begin_and_end_at_once(home):
    await home.start()
    got = await home.ok("sam", "setup/get")
    settings = copy.deepcopy(got["settings"])
    settings["night_on"] |= {"how": "time", "from": "23:00", "to": "23:00"}
    answer = await home.ask("sam", "setup/save", revision=got["revision"], settings=settings)
    assert "same time" in answer["error"]["message"]


@pytest.mark.parametrize("somebody_is_in", [True, False])
async def test_a_phone_that_loses_its_place_at_night(home, somebody_is_in):
    """Night stays on, and Away follows in the morning only if the house has been still."""
    await home.start(away_on="auto", night_on={"how": "time", "from": "11:00", "to": "23:00"})
    await home.wait(20)
    await night(home)
    for who in ("sam", "alex"):
        home.say(f"device_tracker.{who}", "not_home")
    await home.wait(330)
    assert home.mode == "night"
    if somebody_is_in:
        await home.blip("landing")
    home.lookout.settings["night_on"] |= {"from": "01:00", "to": "01:01"}
    await home.wait(30)
    assert home.mode == ("off" if somebody_is_in else "away")
    assert ("Everyone is out" in home.titles) == somebody_is_in


async def test_an_older_file_with_a_night_that_never_begins(home):
    await home.start(night_on={"how": "time", "from": "23:00", "to": "23:00"})
    assert home.lookout.settings["finished"] and home.lookout.settings["night_on"]["how"] == "hand"


async def test_the_history_says_that_a_restart_ended_a_countdown(home):
    await home.start()
    await away(home)
    home.on("front_contact")
    await home.settle()
    await home.wait(12)
    await home.restart()
    texts = [each["text"] for each in await home.history()]
    assert "Home Assistant restarted during an alert" in texts


def test_every_alert_has_a_name():
    folder = Path(__file__).parents[2] / "custom_components" / DOMAIN
    words = json.loads((folder / "strings.json").read_text())
    from custom_components.house_lookout.const import ALERTS

    named = words["entity"]["event"]["alert"]["state_attributes"]["event_type"]["state"]
    assert set(named) == set(ALERTS)
