"""Doors that open by themselves, sensors that are stuck, and settings that change under them."""

import pytest
from lookout_rules.types import Device, Tell
from pretend import AREAS, Config, Home, Mode, Press, SirenOn

NO_UPSTAIRS = {"has_upstairs": False}


def rattle(home, every, hours):
    end = home.t + hours * 3600
    while home.t < end:
        home.open("front")
        home.wait(5)
        home.open("front", False)
        home.wait(every - 5)


@pytest.mark.parametrize("every", [40, 90, 400])
@pytest.mark.parametrize("mode", [Mode.NIGHT, Mode.AWAY])
def test_a_door_in_the_wind_hardly_wakes_anyone(every, mode):
    home = Home(mode)
    rattle(home, every, 6)
    urgent = [tell.key for tell in home.all(Tell) if tell.urgent]
    assert urgent == ["door_no_code"] * 2  # After 4 hours it's worth saying again.
    assert home.tells.count("entry") == 2 and home.tells.count("keeps_opening") == 2
    assert not home.all(SirenOn)
    assert home.records.count("opened") < 80


def test_somebody_coming_in_by_that_door_is_still_a_break_in():
    home = Home(Mode.AWAY)
    rattle(home, 90, 1)
    home.open("front")
    home.wait(3)
    home.see("hall")
    assert home.level == "entry"  # It may be somebody coming home, so they get the time.
    home.wait(46)
    assert home.level == "break_in" and home.all(SirenOn)


def test_at_night_that_door_gets_one_more_warning():
    home = Home(Mode.NIGHT, has_upstairs=True)
    rattle(home, 90, 1)
    home.blip("hall", person=False)
    assert home.level == "entry"
    home.wait(46)
    assert home.level == "warning" and not home.all(SirenOn)
    home.wait(31)
    assert home.level == "break_in" and home.all(SirenOn)


def test_coming_home_through_that_door():
    home = Home(Mode.AWAY)
    rattle(home, 90, 1)
    home.open("front")
    home.see("hall")
    home.press(Press.ITS_ME)
    assert home.view["mode"] == "off" and not home.all(SirenOn)


def test_that_door_is_news_again_hours_later_and_after_the_mode_changes():
    home = Home(Mode.NIGHT)
    rattle(home, 90, 1)
    home.wait(3 * 3600 + 60)
    home.open("front")
    assert home.level == "entry"
    home = Home(Mode.AWAY)
    rattle(home, 90, 1)
    home.mode(Mode.OFF)
    home.mode(Mode.AWAY)
    home.wait(200)
    home.open("front")
    assert home.level == "entry"


def test_another_door_is_not_quiet():
    home = Home(Mode.NIGHT)
    rattle(home, 90, 1)
    home.open("back")
    assert home.level == "entry"


def test_a_stuck_sensor_says_nothing_about_a_door():
    home = Home(Mode.NIGHT, settle=False, **NO_UPSTAIRS)
    home.see("hall")
    home.wait(3 * 3600 + 60)
    home.open("front")
    assert home.level == "entry" and "went_out" not in home.tells
    home.wait(2)
    home.see("lounge")
    home.wait(46)
    assert home.level == "warning"  # Nothing upstairs can say if it's somebody who lives there.
    home.wait(31)
    assert home.all(SirenOn)


def test_somebody_downstairs_just_now_still_goes_out_quietly():
    home = Home(Mode.NIGHT, settle=False, **NO_UPSTAIRS)
    home.wait(3600)
    home.see("hall")
    home.wait(600)
    home.open("front")
    assert "went_out" in home.tells and home.level == "quiet"


def test_people_hear_what_keeps_inside_from_being_watched():
    home = Home(Mode.NIGHT, settle=False, has_upstairs=True)
    home.see("lounge")
    home.up()
    home.up(False)
    home.wait(2 * 3600)
    assert home.view["inside"] == "waiting" and home.view["blocked"] == []
    home.wait(3700)
    assert home.view["blocked"] == ["lounge_1"]
    home.see("lounge", False)
    assert home.view["blocked"] == []


def test_devices_taken_out_of_the_settings_are_forgotten():
    home = Home()
    home.open("front")
    home.send(Device("hall_1", "hall", "Hall sensor", False))
    home.send(Device("lounge_1", "lounge", "Lounge sensor", False))
    config = Config(areas=AREAS)
    doors = {"front": {"new_contact"}, "back": {"back_contact"}}
    home.engine.reconfigure(config, 1_800_000_000.0, {"new_contact", "lounge_1"}, doors)
    states = {area["id"]: area["state"] for area in home.view["areas"]}
    assert (states["hall"], states["lounge"]) == ("quiet", "fault")
    home.log.clear()
    home.mode(Mode.NIGHT)
    assert "left_open" not in home.tells


def test_nobody_said_if_everything_is_ok():
    home = Home(Mode.AWAY)
    home.open("front")
    home.see("hall")
    home.wait(46)
    home.see("hall", False)
    home.press(Press.STOP)
    home.log.clear()
    home.wait(601)
    assert home.tells == ["still_on"] and home.view["mode"] == "away"


def test_a_clock_put_back_does_not_make_a_sensor_look_stuck():
    home = Home(Mode.NIGHT, settle=False, **NO_UPSTAIRS)
    home.wait(7200)
    home.see("hall")
    home.t -= 3600
    home.open("front")
    assert "went_out" in home.tells


@pytest.mark.parametrize("minutes", [20, 40, 100, 170])
@pytest.mark.parametrize("upstairs", [True, False])
def test_a_film_and_then_some_air(minutes, upstairs):
    """Somebody a presence sensor has seen all evening opens a door in that room."""
    home = Home(has_upstairs=upstairs)
    home.see("lounge")
    home.wait(300)
    home.mode(Mode.NIGHT, automatic=True)
    if upstairs:  # The other one goes to bed.
        home.up()
        home.up(False)
    home.wait(minutes * 60)
    home.open("back")
    home.wait(10)
    home.see("lounge", False)
    home.wait(20)
    home.see("lounge")
    home.wait(600)
    assert "went_out" in home.tells and "entry" not in home.tells and not home.all(SirenOn)


def test_somebody_seen_for_many_hours_gets_a_warning_before_any_siren():
    home = Home(Mode.NIGHT, settle=False, has_upstairs=True)
    home.see("lounge")
    home.wait(4 * 3600)
    home.open("back")
    home.see("lounge", False)
    home.see("lounge")
    home.wait(46)
    assert home.level == "warning" and not home.all(SirenOn)


def test_saving_settings_does_not_make_a_stuck_sensor_new():
    home = Home(Mode.NIGHT, settle=False, **NO_UPSTAIRS)
    home.see("hall")
    home.wait(4 * 3600)
    names = {"hall_1", "front_contact"}
    home.engine.reconfigure(home.config, 1_800_000_000.0 + home.t, names, {"front": names})
    home.see("hall")
    home.wait(600)
    home.open("front")
    assert home.level == "entry"


def test_a_loose_door_that_stands_open_is_worth_getting_up_for():
    home = Home(Mode.NIGHT, has_upstairs=True)
    rattle(home, 90, 1)
    home.log.clear()
    home.open("front")
    home.wait(290)
    assert not home.all(Tell)
    home.wait(3600)
    assert home.tells == ["stands_open"] and home.tell("stands_open").urgent
    home.see("hall")  # However much later.
    home.wait(80)
    assert home.all(SirenOn)


def test_a_loose_door_takes_nothing_from_another():
    home = Home(Mode.NIGHT, has_upstairs=True)
    rattle(home, 90, 1)
    home.open("back")
    home.wait(50)
    home.open("front")
    home.open("front", False)
    home.see("hall")
    assert home.level == "break_in"
