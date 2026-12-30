"""Lights that Home Assistant switches, which a camera can take for movement."""

import dataclasses

import pytest
from lookout_rules.types import Device, Mode, Record, Snapshot, Tell
from pretend import AREAS, T0, Home

NIGHT, AWAY, OFF = Mode.NIGHT, Mode.AWAY, Mode.OFF


@pytest.fixture(params=[NIGHT, AWAY])
def home(request) -> Home:
    return Home(request.param, has_upstairs=True)


@pytest.fixture
def away() -> Home:
    return Home(AWAY)


def records(home: Home) -> list[str]:
    return [record.key for record in home.all(Record)]


# What the lights explain


@pytest.mark.parametrize("after", [0, 1, 14])
def test_a_camera_that_notices_the_lights_is_only_in_the_history(home, after):
    home.lights()
    home.wait(after)
    home.flicker()
    home.wait(0.5)
    home.flicker(on=False)
    home.wait(1000)
    assert not home.tells and not home.all(Snapshot)
    assert records(home) == ["moving_lights"]
    assert home.level == "quiet"


def test_two_cameras_that_notice_the_same_lights(home):
    home.lights("hall")
    home.lights("lounge")
    home.wait(1)
    home.flicker("hall", device="cam1")
    home.flicker("lounge", device="cam2")
    home.wait(5)
    home.flicker("hall", False, "cam1")
    home.flicker("lounge", False, "cam2")
    home.wait(1000)
    assert not home.tells


def test_the_lights_say_nothing_by_themselves(home):
    home.lights()
    home.wait(1000)
    assert not home.log


def test_what_the_lights_explained_pairs_with_nothing_later(home):
    home.lights()
    home.flicker()
    home.wait(3)
    home.flicker(on=False)
    home.wait(20)
    home.see("lounge")
    home.wait(1000)
    assert home.tells == ["one_sign"] and not home.sirens


# What they don't


def test_movement_that_goes_on_counts_after_15_seconds(home):
    start = home.t
    home.lights()
    home.wait(2)
    home.flicker()
    home.to(start + 14.9)
    assert not home.tells
    home.to(start + 15)
    assert home.times(Tell, "one_sign") == [start + 15]
    assert home.tell("one_sign").urgent


def test_new_movement_after_15_seconds_counts_at_once(home):
    home.lights()
    home.flicker()
    home.flicker(on=False)
    home.wait(15)
    home.flicker()
    assert home.tells == ["one_sign"]


def test_more_lights_never_put_it_off_again(home):
    start = home.t
    home.lights()
    home.flicker()
    for _ in range(4):
        home.wait(5)
        home.lights()
    assert home.times(Tell, "one_sign") == [start + 15]


def test_a_person_counts_at_once(home):
    home.lights()
    home.see("hall", device="cam")
    assert home.tells == ["one_sign"]


def test_movement_that_turns_out_to_be_a_person_counts_at_once(home):
    start = home.t
    home.lights()
    home.flicker()
    home.wait(3)
    home.see("hall", device="cam")
    assert home.times(Tell, "one_sign") == [start + 3]
    home.wait(20)
    assert home.tells == ["one_sign"], "it isn't said again when the 15 seconds end"


def test_other_sensors_count_at_once(home):
    home.lights()
    home.see("hall", person=False, device="pir")
    assert home.tells == ["one_sign"]


def test_lights_in_another_room_explain_nothing(home):
    home.lights("lounge")
    home.flicker("hall")
    assert home.tells == ["one_sign"]


def test_movement_before_the_lights_counts(home):
    home.flicker()
    home.lights()
    assert home.tells == ["one_sign"]


# Burglars and automatic lights


def test_a_sensor_that_turns_the_lights_on_for_a_burglar(home):
    start = home.t
    home.see("hall", person=False, device="pir")
    home.wait(0.5)
    home.lights()
    home.wait(1)
    home.flicker()
    assert home.level == "warning", "the second sign isn't put off"
    home.wait(30)
    assert home.level == "break_in"
    assert [siren.until for siren in home.sirens] == [T0 + start + 1.5 + 30 + 180]


def test_a_sensor_just_after_the_camera_is_only_late(home):
    start = home.t
    home.lights()
    home.flicker()
    home.wait(4)
    home.see("hall", person=False, device="pir")
    assert home.tells == ["one_sign"]
    home.to(start + 15)
    assert home.level == "warning"


def test_after_a_door_opens_movement_counts_at_once(home):
    home.open("back")
    home.wait(1)
    home.lights()
    home.flicker()
    home.flicker(on=False)
    home.wait(60)
    assert home.level == "break_in" and home.sirens


def test_after_a_door_with_no_code(home):
    home.open("back")
    home.wait(100)
    assert home.tells[-1] == "door_no_code"
    home.lights()
    home.flicker()
    home.flicker(on=False)
    home.wait(30)
    assert home.level == "break_in"


def test_a_door_that_opens_while_the_lights_may_explain_it(home):
    """It isn't somebody indoors going out, and nor is it proof that somebody came in."""
    home.lights()
    home.flicker()
    home.wait(2)
    home.open("back")
    assert home.level == "entry" and "went_out" not in home.tells
    home.wait(2)
    home.flicker(on=False)
    home.wait(41)
    assert home.level == "entry"
    home.wait(5)
    assert home.tells[-1] == "door_no_code" and not home.sirens


def test_a_door_that_opens_and_movement_that_goes_on(home):
    home.lights()
    home.flicker()
    home.wait(2)
    home.open("back")
    home.wait(45)
    assert home.level == "break_in"


def test_a_loose_door_and_the_lights(home):
    home.open("back")
    home.open("back", False)
    home.wait(1000)
    home.open("back")
    home.open("back", False)
    assert home.tells[-1] == "keeps_opening"
    home.lights()
    home.flicker()
    assert home.level == "entry"


def test_a_door_that_was_loose_hours_ago(home):
    home.open("back")
    home.open("back", False)
    home.wait(1000)
    home.open("back")
    home.open("back", False)
    home.wait(1000)
    before = home.tells
    home.lights()
    home.flicker()
    home.flicker(on=False)
    home.wait(60)
    assert home.tells == before


# When inside isn't watched, and other things that happen meanwhile


def test_off_and_a_resident_who_is_up():
    home = Home(NIGHT, has_upstairs=True)
    home.up()
    home.lights()
    home.flicker()
    assert records(home)[-1] == "moving_inside", "as before"
    home = Home(OFF)
    home.lights()
    home.flicker()
    home.wait(100)
    assert records(home) == ["moving_inside"] and not home.tells


def test_turned_off_meanwhile(home):
    home.lights()
    home.flicker()
    home.mode(OFF)
    home.wait(100)
    assert not home.tells


def test_the_camera_stops_answering_meanwhile(home):
    home.lights()
    home.flicker()
    home.send(Device("cam", "hall", "Hall camera", False))
    home.wait(100)
    assert home.tells == ["fault"]


def test_a_restart_meanwhile(home):
    home.lights()
    home.flicker()
    home.wait(2)
    home.restart(5)
    home.wait(1000)
    assert not home.tells


def test_new_settings_meanwhile(home):
    home.lights()
    home.flicker()
    home.engine.reconfigure(home.config, T0 + home.t, {"cam"}, {})
    home.flicker()  # The caller says so again.
    home.wait(14)
    assert not home.tells
    home.wait(1)
    assert home.tells == ["one_sign"]


def test_the_area_is_taken_away_meanwhile(home):
    home.lights()
    home.flicker()
    areas = tuple(area for area in AREAS if area.id != "hall")
    config = dataclasses.replace(home.config, areas=areas)
    home.engine.reconfigure(config, T0 + home.t, set(), {})
    home.wait(100)
    assert not home.tells and "hall" not in home.engine.memory()["lights"]


def test_a_clock_put_back_doesnt_stretch_it(away):
    away.lights()
    away.flicker()
    away.wait(5)
    away.late(0)
    away.t -= 3600
    away.engine.tick(T0 + away.t)
    away.wait(10)
    assert away.tells == ["one_sign"]


def test_memory_from_before_there_was_this_rule(home):
    home.see("hall", person=False)
    memory = home.engine.memory()
    del memory["lights"]
    for devices in memory["seen"].values():
        for on in devices.values():
            del on["lights_until"]
    engine = type(home.engine)(home.config, memory, T0 + home.t)
    engine.start(T0 + home.t)
    assert engine.view(T0 + home.t)["mode"] == home.engine.view(T0 + home.t)["mode"]


def test_strict_and_pets():
    strict = Home(AWAY, signs=1)
    strict.lights()
    strict.flicker()
    strict.flicker(on=False)
    strict.wait(100)
    assert not strict.tells
    strict.lights()
    strict.flicker()
    strict.wait(15)
    assert strict.level == "warning"
    pets = Home(AWAY, movers=True)
    pets.lights()
    pets.flicker()
    pets.flicker(on=False)
    pets.wait(100)
    assert not pets.tells


# A camera that sees movement first, and then that it's a person


def test_outside_a_person_counts_in_full_once_seen(home):
    start = home.t
    home.see("drive", person=False, device="cam")
    home.wait(2)
    home.see("drive", device="cam")
    home.wait(200)
    assert home.times(Tell) == [start + 31, start + 121]
    assert home.tell("lingering").params["person"]


def test_a_person_seen_late_where_somebody_stood_as_it_was_turned_on():
    home = Home(OFF)
    home.see("drive", person=False, device="cam")
    home.mode(NIGHT)
    home.wait(5)
    home.see("drive", device="cam")
    home.wait(1000)
    assert not home.tells, "whoever turned it on may still be there"


def test_with_pets_two_cameras_that_come_to_see_a_person():
    home = Home(AWAY, movers=True)
    for area in ("hall", "lounge"):
        home.see(area, person=False, device=area)
        home.wait(1)
        home.see(area, device=area)
        home.wait(5)
    assert home.tells == ["pet_or_person", "one_sign", "warning"]


def test_with_pets_one_camera_never_confirms_itself():
    home = Home(AWAY, movers=True)
    home.see("hall", person=False, device="cam")
    home.see("hall", device="cam")
    home.wait(1000)
    assert home.tells == ["pet_or_person", "one_sign"] and not home.sirens
