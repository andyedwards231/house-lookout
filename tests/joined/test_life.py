"""Ordinary days, and one that isn't."""

import asyncio
from unittest.mock import patch

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context

from custom_components.house_lookout.const import DOMAIN

from .conftest import CODE


async def night(home):
    """Turn Night on and go to bed."""
    await home.ok("alex", "security/mode", mode="night")
    await home.blip("landing")
    await home.wait(620, 15)
    assert home.lookout.view()["inside"] == "watching"


async def away(home):
    await home.ok("sam", "security/mode", mode="away")
    await home.wait(130)
    assert home.lookout.view()["inside"] == "watching"


async def break_in(home):
    """Open the front door, walk in, and give no code."""
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry"
    await home.blip("hall")
    await home.wait(45)


async def test_an_ordinary_night(home):
    await home.start()
    await night(home)
    # Someone walks past, and someone else stays.
    await home.blip("drive_person", 6)
    assert home.titles == [] and home.called("light.turn_on", "light.drive") == 1
    await home.wait(310)
    assert home.called("light.turn_off", "light.drive") == 1
    home.on("drive_person")
    await home.wait(35)
    assert home.titles == ["Someone is on the driveway"]
    assert home.level == "lingering"
    alert = home.sent[0]
    assert "/api/house_lookout/picture/" in alert["data"]["image"]
    assert home.called("tts.speak") == 1
    await home.wait(95)
    assert home.titles[1].startswith("Someone is still on the driveway")
    home.off("drive_person")
    await home.wait(310)
    # Sam comes down for a glass of water.
    await home.blip("landing")
    await home.blip("hall")
    await home.blip("kitchen")
    await home.wait(30)
    assert len(home.titles) == 2 and home.called("siren.turn_on") == 0
    events = [each for each in await home.history() if each["area"] == "drive"]
    assert [each["key"] for each in events] == ["seen", "still_there"]
    assert events[0]["why"][-1]["text"].startswith("Nobody on the driveway now")
    assert len(events[1]["why"]) == 4 and events[1]["end"] - events[1]["at"] == 130
    pictures = home.lookout.history.query(0, 4e9)
    pictures = [each["pictures"] for each in pictures if each["area"] == "drive"]
    assert [len(each) for each in pictures] == [2, 6]  # Two cameras, once and three times.


async def test_leaving_and_coming_home(home):
    await home.start(away_on="auto")
    home.on("front_contact")
    await home.wait(5)
    home.off("front_contact")
    for who in ("sam", "alex", "car"):
        home.say(f"device_tracker.{who}", "not_home")
    await home.wait(290)
    assert home.mode == "off"
    await home.wait(40)
    assert home.mode == "away"
    page = home.lookout.page(home.users["alex"])
    assert next(a for a in page["areas"] if a["id"] == "car")["text"] == "Out"
    await home.wait(120)
    home.say("device_tracker.sam", "home")
    await home.wait(20)
    assert home.titles == ["Welcome home, Sam"]
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry" and home.titles[-1] == "Front door opened"
    await home.blip("hall")
    assert await home.refused("tablet", "security/press", press="its_me") == "wrong_code"
    await home.ok("tablet", "security/press", press="its_me", code=CODE)
    assert (home.mode, home.level) == ("off", "quiet")
    assert home.called("siren.turn_on") == 0
    door = next(e for e in await home.history() if e["key"] == "entry")
    assert door["why"][-1]["text"] == "Code accepted by Tablet. Lookout turned off"
    # Nobody turned it off by hand, so a restart doesn't turn it on again.
    await home.wait(400, 15)
    assert home.mode == "off"


async def test_asking_about_away_only_once(home):
    await home.start()
    for who in ("sam", "alex"):
        home.say(f"device_tracker.{who}", "not_home")
    await home.wait(330, 15)
    assert home.titles == ["Everyone is out"] and home.mode == "off"
    await home.restart()
    await home.wait(330, 15)
    assert len(home.titles) == 1


async def test_a_break_in(home):
    await home.start()
    await away(home)
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry" and home.titles == ["Front door opened"]
    state = home.hass.states.get("alarm_control_panel.house_lookout")
    assert state.state == "pending"
    await home.blip("hall")
    await home.wait(35)
    assert home.called("siren.turn_on") == 0
    await home.wait(10)
    assert home.level == "break_in"
    assert home.hass.states.get("siren.hall").state == "on"
    assert home.hass.states.get("switch.bell").state == "on"
    assert home.hass.states.get("siren.outside").state == "off"
    assert "Lookout has turned on the sirens." in home.sent[-1]["message"]
    page = home.lookout.page(home.users["tablet"])
    assert page["headline"] == "Possible break-in" and page["needs_code"]
    assert page["sirens"]["area"] is None and page["incident"]["can_sound"]
    assert [each["text"] for each in page["incident"]["times"]][0].startswith("Front door opened")
    # The code, on the wall tablet.
    assert await home.refused("tablet", "security/press", press="stop") == "wrong_code"
    assert await home.refused("tablet", "security/press", press="stop", code="1111") == "wrong_code"
    assert home.hass.states.get("siren.hall").state == "on"
    await home.ok("tablet", "security/press", press="stop", code=CODE)
    assert home.hass.states.get("siren.hall").state == "off"
    assert home.hass.states.get("switch.bell").state == "off"
    assert home.level == "checking"
    # The same account isn't asked again. Another is.
    assert not home.lookout.page(home.users["tablet"])["needs_code"]
    assert home.lookout.page(home.users["alex"])["needs_code"]
    assert await home.refused("alex", "security/press", press="all_ok") == "wrong_code"
    await home.ok("alex", "security/press", press="sound_again")
    assert home.hass.states.get("siren.hall").state == "on"
    await home.ok("tablet", "security/press", press="stop")
    await home.ok("tablet", "security/press", press="all_ok")
    assert home.mode == "off" and home.lookout.page(home.users["tablet"])["needs_code"]
    events = [e for e in await home.history() if e["level"] == "break_in"]
    assert len(events) == 1 and events[0]["text"].startswith("Possible break-in")
    said = [line["text"] for line in events[0]["why"]]
    assert "Movement in the hall" in said and "Alarm stopped by Tablet" in said


async def test_sirens_stop_by_themselves(home):
    await home.start()
    await away(home)
    await break_in(home)
    await home.wait(170)
    assert home.hass.states.get("siren.hall").state == "on"
    await home.wait(15)
    assert home.hass.states.get("siren.hall").state == "off" and home.level == "break_in"


async def test_practice_never_sounds_sirens_and_says_when_it_ends(home):
    await home.start(practice={"on": True, "days": 1, "until": 1894399200 + 3600})
    assert home.hass.states.get("binary_sensor.house_lookout_practice").state in ("on", "off")
    until = home.lookout.now() + 3600
    home.lookout.settings["practice"]["until"] = until
    await home.lookout.async_new_settings()
    await home.settle()
    assert home.hass.states.get("binary_sensor.house_lookout_practice").state == "on"
    await away(home)
    await break_in(home)
    assert home.level == "break_in" and home.called("siren.turn_on") == 0
    event = next(e for e in await home.history() if e["level"] == "break_in")
    assert event["practice"]
    await home.ok("sam", "security/mode", mode="off")
    home.sent.clear()
    await home.wait(3700, 60)
    assert home.titles == ["Practice has finished"]
    await home.restart()
    await home.wait(60)
    assert len(home.titles) == 1


async def test_restarts_at_each_stage(home):
    await home.start()
    await away(home)
    await home.restart()
    assert home.mode == "away" and home.called("siren.turn_off") == 0
    await home.wait(70)
    home.on("back_door")
    await home.settle()
    assert home.titles == ["Back door opened"] and home.level == "entry"
    await home.restart()
    assert (home.mode, home.level) == ("away", "urgent")
    assert home.titles[-1] == "Home Assistant restarted during an alert"
    await home.wait(200)
    assert home.called("siren.turn_on") == 0
    # And while the sirens sound, with the power cut before they were stopped.
    await home.wait(700, 15)
    home.on("larder_window")
    await home.settle()
    assert home.titles[-1] == "Larder window opened"
    await home.blip("hall")
    await home.wait(45)
    assert home.hass.states.get("siren.hall").state == "on"
    await home.restart(sounding="siren.hall")
    assert home.called("siren.turn_off", "siren.hall") >= 1
    assert home.hass.states.get("siren.hall").state == "off"
    assert home.lookout.view()["sirens"] is None and home.level == "break_in"
    assert home.lookout.view()["incident"]["times"]
    await home.wait(60)
    assert home.called("siren.turn_on") == 0


async def test_saving_settings_during_a_siren(home):
    await home.start()
    await away(home)
    await break_in(home)
    setup = await home.ok("sam", "setup/get")
    settings = setup["settings"]
    settings["entry_seconds"] = 60
    settings["areas"] = [each for each in settings["areas"] if each["id"] != "kitchen"]
    calls = home.called("siren.turn_off")
    answer = await home.ok("sam", "setup/save", revision=setup["revision"], settings=settings)
    assert answer == {"revision": setup["revision"] + 1}
    assert home.level == "break_in" and home.lookout.view()["sirens"]
    assert home.hass.states.get("siren.hall").state == "on"
    assert home.called("siren.turn_off") == calls
    # Not from the tablet, which could set its way around the code.
    again = {"revision": setup["revision"] + 1, "settings": settings}
    assert await home.refused("tablet", "setup/save", **again) == "not_allowed"
    assert await home.refused("tablet", "setup/code", code="1111") == "not_allowed"
    await home.ok("alex", "security/press", press="stop", code=CODE)
    assert home.hass.states.get("siren.hall").state == "off"


async def test_a_save_that_changes_no_device_forgets_nobody(home):
    await home.start()
    await night(home)
    home.on("drive_person")
    await home.wait(20)
    setup = await home.ok("sam", "setup/get")
    setup["settings"]["siren_minutes"] = 5
    await home.ok("sam", "setup/save", revision=setup["revision"], settings=setup["settings"])
    await home.wait(12)
    assert home.titles == ["Someone is on the driveway"]


async def test_a_door_left_open(home):
    home.on("front_contact")
    await home.start()
    page = home.lookout.page(home.users["alex"])
    assert next(a for a in page["areas"] if a["id"] == "front")["text"] == "Open"
    await home.ok("alex", "security/mode", mode="night")
    assert home.titles == ["Front door is open"]
    assert home.level == "quiet"


async def test_the_car_is_locked_at_bedtime(home):
    await home.start()
    home.say("lock.car", "unlocked")
    await home.ok("alex", "security/mode", mode="night")
    assert home.titles == ["Sam’s car is unlocked"]
    page = home.lookout.page(home.users["alex"])
    assert next(a for a in page["areas"] if a["id"] == "car")["text"] == "Unlocked"


async def test_low_battery_once(home):
    await home.start()
    for level in ("19", "18", "unavailable", "21", "17"):
        home.say("sensor.tablet_battery", level)
        await home.wait(16)
    assert home.titles == ["Low battery: Hall tablet"]
    home.say("sensor.tablet_battery", "100")
    await home.wait(16)
    home.say("sensor.tablet_battery", "10")
    await home.wait(16)
    assert len(home.titles) == 2


async def test_a_device_that_stops_and_what_isnt_covered(home):
    await home.start()
    await away(home)
    home.say("binary_sensor.drive_person", "unavailable")
    await home.wait(200)
    page = home.lookout.page(home.users["alex"])
    assert page["protected"] == "partly" and len(page["problems"]) == 1
    assert page["headline"] == "Away, but the driveway isn’t covered"
    assert page["detail"].startswith("Drive person stopped answering.")
    assert home.hass.states.get("binary_sensor.house_lookout_needs_attention").state == "on"
    home.off("drive_person")
    await home.wait(10)
    page = home.lookout.page(home.users["alex"])
    assert (page["protected"], page["problems"]) == ("full", [])
    fault = [e for e in await home.history() if e["key"] == "fault"]
    assert len(fault) == 1 and fault[0]["end"] and len(fault[0]["why"]) == 2


async def test_two_very_different_homes(empty):
    """A flat with one door and one sensor, and no sirens, speakers, people or tablet."""
    flat = empty
    await flat.start(
        areas=[
            {
                "id": "a",
                "name": "Balcony",
                "kind": "private",
                "movement": [flat.ref("binary_sensor.balcony")],
            },
            {
                "id": "b",
                "name": "Door",
                "kind": "way_in",
                "opens": [flat.ref("lock.flat", "locked")],
            },
            {"id": "c", "name": "Room", "kind": "inside"},
        ],
        practice={"on": False},
    )
    page = flat.lookout.page(flat.users["alex"])
    assert (page["mode"], page["ready"], page["devices"]) == ("off", True, 2)
    await flat.ok("alex", "security/mode", mode="away")
    await flat.wait(130)
    page = flat.lookout.page(flat.users["alex"])
    assert page["protected"] == "partly" and "room isn’t covered" in page["headline"]
    flat.on("balcony")
    await flat.wait(70)
    assert flat.level == "lingering"
    flat.say("lock.flat", "unlocked")
    await flat.wait(50)
    assert flat.level == "urgent"
    await flat.ok("alex", "security/mode", mode="off", code=CODE)
    assert flat.sent == [] and flat.calls == []


async def test_nothing_happens_before_setup_is_finished(home):
    home.settings["finished"] = False
    await home.start(practice={"on": True, "days": 7})
    page = home.lookout.page(home.users["sam"])
    assert (page["finished"], page["areas"], page["mode"]) == (False, [], "off")
    assert await home.refused("sam", "security/mode", mode="night") == "not_ready"
    home.on("drive_person")
    await home.wait(200)
    assert home.sent == [] and await home.history() == []
    await home.ok("sam", "setup/finish")
    page = home.lookout.page(home.users["sam"])
    assert page["finished"] and len(page["areas"]) == 6
    assert page["practice_until"] == home.lookout.now() + 7 * 86400
    assert f"{DOMAIN}.memory" in home.storage


async def test_the_ai_can_only_quieten(home):
    looks = []

    async def reply(call):
        looks.append(call.data)
        return {"data": {"description": "A person on the path next door.", "next_door": "sure"}}

    from homeassistant.core import SupportsResponse

    home.hass.services.async_register(
        "ai_task", "generate_data", reply, supports_response=SupportsResponse.ONLY
    )
    await home.start(ai={"on": True, "ref": home.ref("ai_task.helper", "unknown")})
    home.on("drive_person")
    await home.wait(5)
    assert looks == []  # Off, so nothing leaves the house.
    home.off("drive_person")
    await night(home)
    home.on("drive_person")
    await home.wait(35)
    assert len(looks) == 1 and home.called("tts.speak") == 0
    assert "A person on the path next door." in home.sent[0]["message"]
    await home.wait(95)
    assert home.level == "lingering"


async def test_out_in_the_night_and_back(home):
    await home.start()
    await night(home)
    await home.blip("landing")
    await home.blip("hall")
    home.on("back_door")
    await home.wait(5)
    home.off("back_door")
    assert home.titles == ["Back door opened"] and home.level == "quiet"
    await home.wait(120, 15)
    await home.blip("back_door")
    await home.blip("hall")
    await home.wait(60)
    assert len(home.titles) == 1 and home.called("siren.turn_on") == 0
    texts = [each["text"] for each in await home.history()]
    assert "Back door opened again. Someone came back in" in texts


async def test_night_with_nothing_upstairs(home):
    """Movement inside is only kept, and only a door starts anything."""
    await home.start(upstairs=[])
    await home.ok("alex", "security/mode", mode="night")
    assert home.lookout.view()["inside"] == "doors"
    assert home.hass.states.get("alarm_control_panel.house_lookout").state == "armed_night"
    await home.wait(700, 15)
    await home.blip("hall")
    await home.blip("kitchen")
    await home.wait(30)
    assert home.titles == [] and home.level == "quiet"
    await home.wait(700, 15)
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry"
    await home.blip("hall")
    await home.wait(43)
    assert home.level == "warning" and home.called("siren.turn_on") == 0
    await home.wait(30)
    assert home.level == "break_in" and home.called("siren.turn_on") >= 1


async def test_a_stuck_disk_never_holds_up_the_sirens(home):
    await home.start()
    await away(home)

    async def stuck(_data):
        await asyncio.Event().wait()

    home.on("front_contact")
    await home.blip("hall")
    await home.wait(38)
    assert home.level == "entry" and home.called("siren.turn_on") == 0
    with (
        patch.object(home.lookout._memory, "async_save", stuck),
        patch.object(home.lookout.actor.sirens._store, "async_save", stuck),
    ):
        while home.level == "entry":
            await home.wait(0.5)
        began = home.lookout.now()
        while not home.called("siren.turn_on") and home.lookout.now() - began < 10:
            await home.wait(0.1)
        assert home.lookout.now() - began <= 2.1
        await home.ok("sam", "security/press", press="stop")
        assert home.hass.states.get("siren.hall").state == "off"


async def test_lights_that_an_automation_turns_off(home):
    """The camera in the hall takes the change of light for movement."""
    hall = next(area for area in home.settings["areas"] if area["id"] == "hall")
    hall["room_lights"] = [home.ref("light.lamp", "on")]
    await home.start()
    await away(home)

    async def off(context):
        """What an entity does when it's asked."""
        home.hass.bus.async_fire(
            EVENT_CALL_SERVICE, {"domain": "light", "service": "turn_off"}, context=context
        )
        home.hass.states.async_set("light.lamp", "off", context=context)
        await home.settle()

    await off(Context())
    await home.wait(1, 1)
    await home.blip("hall", 3)
    await home.wait(700, 20)
    assert home.titles == [] and home.level == "quiet"
    texts = [event["text"] for event in await home.history()]
    assert "Movement in the hall, just after the lights changed" in texts

    # The same movement when the light was switched at the wall.
    home.say("light.lamp", "on")
    await home.blip("hall", 3)
    assert home.titles == ["Movement in the hall"]
