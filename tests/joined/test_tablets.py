"""Wall tablets: charging, screens, and cameras that come up by themselves."""

import pytest

from custom_components.house_lookout.settings import SettingsError, check_settings, upgrade_settings

PLUG, SCREEN, BATTERY = "switch.tablet_charger", "switch.tablet_screen", "sensor.tablet_battery"


def choose(home, **changes):
    home.settings["tablets"][0] |= changes


def charger(home, state="off"):
    choose(home, charger=home.ref(PLUG, state))


def doorbell(home, entity_id="binary_sensor.doorbell", state="off", **attributes):
    home.settings["shows"] = [
        {
            "id": "s1",
            "name": "Someone’s at the door",
            "when": home.ref(entity_id, state, **attributes),
            "camera": home.ref("camera.porch", "idle"),
            "seconds": 30,
        }
    ]


def showing(home, who="tablet"):
    return home.lookout.page(home.users[who])["showing"]


async def level(home, value):
    home.say(BATTERY, str(value))
    await home.wait(16)
    return home.hass.states.get(PLUG).state


async def test_charging_starts_when_low_and_stops_when_high_enough(home):
    charger(home)
    await home.start()
    assert [await level(home, each) for each in (80, 21, 20, 50, 84, 85, 60, 19)] == [
        *("off", "off", "on", "on", "on", "off", "off", "on")
    ]
    assert (home.called("switch.turn_on", PLUG), home.called("switch.turn_off", PLUG)) == (2, 1)


async def test_charging_works_before_lookout_is_set_up(home):
    charger(home)
    await home.start(finished=False)
    assert await level(home, 10) == "on"


async def test_a_flat_tablet_is_charged_for_a_while(home):
    charger(home)
    await home.start()
    assert await level(home, "unavailable") == "off"
    await home.wait(500, 15)
    assert home.hass.states.get(PLUG).state == "off", "it may only have lost touch"
    await home.wait(120, 15)
    assert home.hass.states.get(PLUG).state == "on"
    await home.wait(4 * 3600, 300)
    assert home.hass.states.get(PLUG).state == "off"
    home.say(PLUG, "on")
    await home.wait(1200, 60)
    assert home.hass.states.get(PLUG).state == "on", "after that it's left to people"
    assert await level(home, 90) == "off"


async def test_a_plug_that_ignores_lookout_isnt_asked_over_and_over(home):
    charger(home)
    await home.start()
    home.say(PLUG, "unavailable")
    assert await level(home, 10) == "unavailable"
    assert home.called("switch.turn_on", PLUG) == 0
    home.say(PLUG, "off")
    for _ in range(8):
        await home.wait(15, 15)
        home.say(PLUG, "off")
    assert 2 <= home.called("switch.turn_on", PLUG) <= 3


async def test_the_warning_waits_for_the_charger_to_have_a_chance(home):
    charger(home)
    await home.start()
    await level(home, 18)
    assert home.titles == []
    await level(home, 15)
    assert home.titles == ["Low battery: Hall tablet"]


@pytest.mark.parametrize(("warn", "said"), [(0, 0), (10, 1)])
async def test_when_to_warn_is_a_choice(home, warn, said):
    choose(home, warn=warn)
    await home.start()
    for each in (11, 9, 0):
        home.say(BATTERY, str(each))
        await home.wait(16)
        if each == 11:
            assert home.titles == []
    assert len(home.titles) == said


async def test_movement_wakes_the_screen_and_quiet_turns_it_off(home):
    choose(home, wake=[home.ref("binary_sensor.by_tablet")], screen_off=2)
    await home.start()
    home.on("by_tablet")
    await home.settle()
    assert home.hass.states.get(SCREEN).state == "on"
    await home.wait(300, 15)
    assert home.hass.states.get(SCREEN).state == "on", "something is still moving"
    home.off("by_tablet")
    await home.wait(90, 15)
    await home.ok("tablet", "security/touched")
    await home.wait(90, 15)
    assert home.hass.states.get(SCREEN).state == "on", "someone touched it"
    await home.wait(45, 15)
    assert home.hass.states.get(SCREEN).state == "off"
    assert home.lookout.page(home.users["tablet"])["tablet_touches"] is True
    assert home.lookout.page(home.users["alex"])["tablet_touches"] is False


async def test_a_screen_turned_on_by_hand_gets_its_time(home):
    choose(home, screen_off=1)
    await home.start()
    await home.wait(300, 15)
    home.say(SCREEN, "on")
    await home.wait(45, 15)
    assert home.hass.states.get(SCREEN).state == "on"
    await home.wait(30, 15)
    assert home.hass.states.get(SCREEN).state == "off"


async def test_the_screen_stays_on_during_an_alarm(home):
    choose(home, screen_off=1)
    await home.start()
    await home.ok("alex", "security/mode", mode="night")
    await home.wait(130)
    home.say(SCREEN, "on")
    home.on("front_contact")
    await home.settle()
    assert home.level == "entry"
    await home.wait(150, 15)
    assert home.level != "quiet" and home.hass.states.get(SCREEN).state == "on"
    assert home.called("switch.turn_off", SCREEN) == 0


async def test_the_doorbell_brings_up_its_camera_for_a_while(home):
    doorbell(home)
    await home.start()
    assert showing(home) is None
    home.on("doorbell")
    await home.settle()
    first = showing(home)
    assert (first["camera"], first["title"]) == ("camera.porch", "Someone’s at the door")
    assert home.hass.states.get(SCREEN).state == "on"
    assert showing(home, "alex") is None, "only tablets"
    await home.wait(20)
    home.off("doorbell")
    home.on("doorbell")
    await home.settle()
    assert showing(home)["id"] != first["id"]
    await home.wait(20)
    assert showing(home), "a second ring starts the time again"
    await home.wait(15)
    assert showing(home) is None


async def test_movement_after_the_doorbell_doesnt_cut_it_short(home):
    doorbell(home)
    home.settings["shows"].append(
        {
            "id": "s2",
            "name": "Someone’s outside",
            "when": home.ref("binary_sensor.porch_motion", "off", device_class="motion"),
            "camera": home.settings["shows"][0]["camera"],
            "seconds": 15,
        }
    )
    await home.start()
    home.on("porch_motion")
    await home.settle()
    assert showing(home)["title"] == "Someone’s outside"
    home.on("doorbell")
    home.off("porch_motion")
    home.on("porch_motion")
    await home.settle()
    await home.wait(20)
    assert showing(home), "the doorbell asked for 30 seconds"
    await home.wait(15)
    assert showing(home) is None


async def test_a_doorbell_that_comes_back_hasnt_rung(home):
    doorbell(home, state="unavailable")
    await home.start()
    for state in ("on", "off", "unavailable", "on"):
        home.say("binary_sensor.doorbell", state)
        await home.settle()
        assert showing(home) is None, state


async def test_a_doorbell_that_is_an_event(home):
    kinds = {"event_types": ["ring", "motion"]}
    doorbell(home, "event.doorbell", "unknown", event_type=None, **kinds)
    await home.start()
    rang = []
    for state, kind in (
        ("2027-01-01T10:00:00+00:00", "motion"),
        ("2027-01-01T10:01:00+00:00", "ring"),
    ):
        home.say("event.doorbell", state, event_type=kind, **kinds)
        await home.settle()
        rang.append(bool(showing(home)))
    assert rang == [False, True]
    await home.wait(35)
    home.say("event.doorbell", "unavailable", event_type=None, **kinds)
    home.say("event.doorbell", "2027-01-01T10:01:00+00:00", event_type="ring", **kinds)
    await home.settle()
    assert showing(home) is None


async def test_new_settings_are_followed_at_once(home):
    await home.start()
    doorbell(home)
    found = await home.ok("sam", "setup/get")
    changed = found["settings"] | {"shows": home.settings["shows"]}
    await home.ok("sam", "setup/save", revision=found["revision"], settings=changed)
    home.on("doorbell")
    await home.settle()
    assert showing(home)
    checks = (await home.ok("sam", "setup/check", settings=changed))["checks"]
    assert [each["ok"] for each in checks if each["name"] == "Wall tablets"] == [True]


def test_old_settings_get_the_new_choices_and_change_nothing():
    old = {"id": "t1", "name": "Hall", "user_id": "u", "screen": None, "battery": None}
    settings = upgrade_settings({"tablets": [old]})
    assert settings["shows"] == []
    assert settings["tablets"] == [
        old
        | {"wake": [], "screen_off": 0, "warn": 20}
        | {"charger": None, "charge_from": 20, "charge_to": 85}
    ]


def test_charging_needs_room_between_starting_and_stopping():
    tablet = {"id": "t1", "name": "Hall", "user_id": "u", "charge_from": 40, "charge_to": 45}
    check_settings({"tablets": [tablet]})
    with pytest.raises(SettingsError, match="at least 10%"):
        check_settings({"tablets": [tablet | {"charger": {"entity_id": "switch.plug"}}]})
