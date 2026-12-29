"""Ways in, inside, break-ins and what follows them."""

import dataclasses

import pytest
from lookout_rules.types import (
    Arrived,
    Clear,
    Device,
    Kind,
    Mode,
    Press,
    Record,
    SirenOff,
    SirenOn,
    Snapshot,
    Tell,
)
from pretend import AREAS, T0, Home

NIGHT, AWAY, OFF = Mode.NIGHT, Mode.AWAY, Mode.OFF


@pytest.fixture(params=[NIGHT, AWAY])
def home(request) -> Home:
    return Home(request.param, has_upstairs=True)


@pytest.fixture
def night() -> Home:
    return Home(NIGHT, has_upstairs=True)


@pytest.fixture
def away() -> Home:
    return Home(AWAY)


def broken_in(home: Home) -> float:
    """A door with no code, then movement: a break-in now."""
    home.open("back")
    home.see("hall")
    home.wait(45)
    assert home.level == "break_in"
    return home.t


# Ways in


def test_door_then_movement_is_a_break_in(home):
    start = home.t
    home.open("back")
    entry = home.tell("entry")
    assert entry.speak and not entry.urgent and entry.buttons == (Press.ITS_ME,)
    assert home.view["countdown"] == {"kind": "entry", "ends": T0 + start + 45, "seconds": 45}
    home.wait(10)
    home.see("hall")
    home.wait(34)
    assert not home.sirens
    home.wait(1)
    assert home.all(SirenOn) == [SirenOn(None, T0 + start + 45 + 180)]
    tell = home.tell("break_in")
    assert tell.urgent and tell.backup and tell.speak and tell.buttons == (Press.STOP,)
    assert home.steps == ["entry", "break_in"]


def test_code_in_time(home):
    home.open("front")
    home.wait(5)
    home.blip("hall")
    home.wait(39.9)
    home.press(Press.ITS_ME)
    assert home.view["mode"] == "off" and "welcome" in home.records
    assert home.all(Clear)
    home.wait(5000)
    assert not home.sirens


def test_more_doors_dont_restart_the_countdown(home):
    start = home.t
    home.open("back")
    home.see("hall")
    home.wait(30)
    home.open("front")
    home.open("back", False)
    home.open("back")
    home.wait(15)
    assert home.times(SirenOn) == [start + 45] and home.tells.count("entry") == 1


def test_door_with_nobody_then_movement(home):
    home.open("back")
    home.wait(45)
    assert home.tell("door_no_code").urgent and home.level == "urgent" and not home.sirens
    home.wait(299)
    home.see("hall")
    assert home.level == "break_in" and len(home.all(SirenOn)) == 1


def test_door_with_nobody_is_over_after_five_minutes(home):
    home.open("back")
    home.wait(345)
    assert home.level == "quiet"
    home.see("hall")
    assert home.tells[-1] == "one_sign" and not home.sirens


def test_code_just_after_the_countdown(home):
    home.open("front")
    home.wait(50)
    home.press(Press.ITS_ME)
    assert home.view["mode"] == "off"
    home.see("hall")
    assert not home.sirens


def test_second_door_after_no_code_gets_its_own_countdown(home):
    home.open("back")
    home.wait(100)
    home.open("front")
    home.see("hall")
    assert home.level == "entry"
    home.wait(45)
    assert home.level == "break_in"


def test_one_sign_is_enough_when_strict():
    home = Home(AWAY, signs=1)
    home.open("back")
    home.wait(45)
    assert home.level == "break_in"
    home = Home(AWAY, signs=1)
    home.see("hall")
    assert home.level == "warning"
    home.wait(30)
    assert home.level == "break_in"


def test_from_indoors_at_night():
    home = Home(NIGHT, settle=False)
    home.blip("hall")
    home.wait(60)
    home.open("back")
    assert home.records[-1] == "went_out"
    told = home.tell("went_out")
    assert not (told.urgent or told.speak) and told.level == "quiet"
    assert home.view["hold_until"] == T0 + home.t + 600
    home.see("garden")
    home.wait(500)
    assert home.tells == ["went_out"]


def test_not_from_indoors_when_nothing_moved():
    home = Home(NIGHT, settle=False)
    home.blip("hall")
    home.wait(61)
    home.open("back")
    assert home.level == "entry"
    home.see("lounge")
    home.wait(45)
    assert home.level == "warning", "waiting doesn't matter once a door has opened"


def test_upstairs_is_from_indoors_only_with_nothing_better():
    home = Home(NIGHT, has_upstairs=True)
    home.up()
    home.wait(5)
    home.open("back")
    assert home.level == "entry"
    areas = tuple(area for area in AREAS if area.kind is not Kind.INSIDE)
    for wait, level in ((60, "quiet"), (61, "entry")):
        home = Home(NIGHT, has_upstairs=True, areas=areas)
        home.up()
        home.wait(wait)
        home.open("back")
        assert home.level == level


def test_not_from_indoors_when_inside_is_watched(night):
    night.blip("hall")
    night.wait(5)
    night.open("back")
    assert night.level == "entry"


def test_seen_at_the_doorbell_from_indoors_holds():
    home = Home(NIGHT, settle=False)
    home.see("hall")
    home.wait(300)
    home.see("front")
    home.wait(200)
    assert not home.tells


def test_leaving_after_turning_away_on():
    home = Home(AWAY, settle=False)
    home.see("hall")
    home.wait(119)
    home.open("front")
    home.open("car")
    assert home.records[-2:] == ["went_out", "went_out"] and not home.tells
    assert home.view["hold_until"]
    home.open("car", device="boot")
    assert not home.tells
    automatic = Home()
    automatic.mode(AWAY, automatic=True)
    automatic.wait(30)
    automatic.open("front")
    automatic.open("car")
    assert automatic.tells == ["entry", "car_opened"], "nobody was there to be leaving"
    late = Home(AWAY, settle=False)
    late.wait(120)
    late.open("front")
    late.open("car")
    assert late.tells == ["entry", "car_opened"]


def test_door_already_open_is_ignored_until_it_closes():
    home = Home()
    home.open("back")
    home.mode(NIGHT)
    left = home.tell("left_open")
    assert left.area == "back" and not left.urgent and not left.speak
    home.wait(1000)
    home.open("back")
    assert home.level == "quiet"
    home.open("back", False)
    home.open("back")
    assert home.level == "entry"


# Inside


def test_waiting_until_still():
    home = Home(NIGHT, settle=False, has_upstairs=True)
    home.up()
    home.up(False)
    home.wait(300)
    home.see("lounge")
    home.wait(3000)
    assert home.view["inside"] == "waiting" and not home.tells
    home.see("lounge", False)
    home.wait(599)
    assert home.view["inside"] == "waiting"
    home.wait(1)
    assert home.view["inside"] == "watching"


def test_waiting_until_gone_upstairs():
    home = Home(NIGHT, settle=False, has_upstairs=True)
    home.wait(5000)
    assert home.view["inside"] == "waiting"
    home.up()
    home.wait(119)
    assert home.view["inside"] == "waiting", "they may be on their way down"
    home.wait(1)
    assert home.view["inside"] == "watching"


def test_coming_down_is_let_off_until_still():
    home = Home(NIGHT, has_upstairs=True)
    home.up()
    assert home.view["inside"] == "let_off"
    home.wait(20)
    home.blip("hall")
    home.blip("lounge")
    home.open("back")
    assert home.tells == ["went_out"]
    home.wait(600)
    assert home.view["inside"] == "watching"
    home.see("hall")
    assert home.tells == ["went_out", "one_sign"]


def test_away_watches_after_two_minutes():
    home = Home(AWAY, settle=False)
    home.blip("hall")
    home.wait(60)
    home.blip("lounge")
    home.wait(59.9)
    assert not home.tells
    home.wait(1)
    home.blip("hall")
    assert home.tells == ["one_sign"], "what was seen before doesn't count"
    home.up()
    assert home.view["inside"] == "watching"


def test_one_device_never_sounds_a_siren(home):
    for _ in range(20):
        home.blip("hall")
        home.wait(50)
    assert home.tells == ["one_sign", "one_sign"]
    tell = home.all(Tell)[0]
    assert tell.urgent and tell.speak == (home.view["mode"] == "night")
    assert not home.sirens


def test_two_devices_warn_then_sound(home):
    home.blip("hall")
    home.wait(120)
    home.blip("lounge")
    start = home.t
    warning = home.tell("warning")
    assert warning.urgent and warning.speak and warning.buttons == (Press.ITS_ME,)
    assert home.view["countdown"]["kind"] == "warning"
    home.wait(100)
    assert home.times(SirenOn) == [start + 30]


def test_two_devices_too_far_apart(home):
    home.blip("hall")
    home.wait(121)
    home.blip("lounge")
    home.wait(1000)
    assert "warning" not in home.tells and not home.sirens


@pytest.mark.parametrize(
    "one, two, level", [(0, 0, "quiet"), (1, 0, "urgent"), (0, 1, "urgent"), (1, 1, "warning")]
)
def test_movers_need_a_person(one, two, level):
    home = Home(AWAY, movers=True)
    home.blip("hall", person=bool(one))
    home.blip("lounge", person=bool(two))
    assert home.level == level


def test_movers_alone_never_confirm_when_strict():
    home = Home(AWAY, movers=True, signs=1)
    home.see("hall", person=False)
    assert home.level == "quiet" and home.tells == ["pet_or_person"]


def test_pets_are_told_of_once_and_quietly():
    home = Home(NIGHT, movers=True, has_upstairs=True)
    for _ in range(9):
        home.blip("hall", person=False)
        home.wait(400)
    tell = home.tell("pet_or_person")
    assert not (tell.urgent or tell.speak or tell.buttons) and home.tells == ["pet_or_person"]
    assert home.records.count("moving_inside") == 8
    home.mode(AWAY)
    home.wait(200)
    home.blip("hall", person=False)
    assert home.tells == ["pet_or_person"] * 2


@pytest.mark.parametrize("mode", [NIGHT, AWAY])
def test_with_pets_movement_after_a_door_still_counts(mode):
    home = Home(mode, movers=True, has_upstairs=True)
    home.open("back")
    home.wait(60)
    home.see("hall", person=False)
    assert home.level == "break_in"


# Residents


def test_resident_who_got_up_is_warned_first():
    for no_upstairs in (True, False):
        for wait in (20, 60):  # Within the countdown, and after it.
            home = Home(NIGHT, has_upstairs=not no_upstairs)
            start = home.t
            home.open("back")
            home.wait(wait - 5)
            home.up()
            home.wait(5)
            home.see("hall")
            home.to(start + 65)
            warning = home.tell("warning")
            assert home.level == "warning" and warning.params["after_door"] is True
            assert warning.params["seconds"] == 30 and warning.urgent and warning.speak
            home.press(Press.ITS_ME)
            assert (home.view["mode"], home.view["inside"]) == (
                "night",
                "doors" if no_upstairs else "let_off",
            )
            home.wait(5000)
            assert not home.sirens


def test_resident_warning_not_answered_sounds():
    home = Home(NIGHT)
    start = home.t
    home.open("back")
    home.see("hall")
    home.wait(500)
    assert home.times(SirenOn) == [start + 75]


def test_no_such_warning_when_away_or_before_the_door():
    away = Home(AWAY)
    away.open("back")
    away.up()
    away.see("hall")
    away.wait(45)
    assert away.level == "break_in"
    earlier = Home(NIGHT, has_upstairs=True)
    earlier.up()
    earlier.wait(5)
    earlier.open("back")
    earlier.see("hall")
    earlier.wait(45)
    assert earlier.level == "break_in"


# Out and back in, and homes with nothing upstairs


def gone_out(minutes: float = 3, **config) -> Home:
    home = Home(NIGHT, settle=False, **config)
    home.blip("hall")
    home.open("back")
    home.open("back", False)
    home.log.clear()
    home.wait(minutes * 60)
    return home


@pytest.mark.parametrize("has_upstairs", [False, True])
def test_same_door_soon_after_is_coming_back(has_upstairs):
    home = gone_out(10, has_upstairs=has_upstairs)
    home.open("back")
    home.blip("hall")
    home.blip("lounge")
    home.wait(590)
    assert home.records[:1] == ["came_back"] and not home.tells
    assert home.view["inside"] != "watching"


def test_another_door_or_too_late_is_a_countdown_then_a_warning():
    for minutes, door in ((3, "front"), (10.1, "back")):
        home = gone_out(minutes, has_upstairs=True)
        home.open(door)
        home.see("hall")
        assert home.level == "entry"
        home.wait(45)
        assert home.level == "warning", "someone is out, so it may be them"
        home.wait(30)
        assert home.level == "break_in"


def test_coming_back_counts_once():
    home = gone_out()
    home.open("back")
    home.blip("hall")
    home.open("back", False)
    home.wait(100)
    home.open("back")
    assert home.level == "entry"


def test_out_before_night_came_on():
    home = Home(has_upstairs=True)
    home.blip("hall")
    home.open("back")
    home.open("back", False)
    home.wait(200)
    home.mode(NIGHT, automatic=True)
    home.wait(200)
    home.open("back")
    assert home.records[-1] == "came_back" and not home.tells


def test_nobody_is_out_once_away_is_on():
    home = gone_out()
    home.mode(AWAY)
    home.wait(130)
    home.open("back")
    home.see("hall")
    home.wait(45)
    assert home.level == "break_in"


def test_back_through_a_door_left_open_is_asked_for_the_code_first():
    home = Home(NIGHT, settle=False, has_upstairs=True)
    home.up()
    home.blip("hall")
    home.open("back")
    home.wait(1200)
    assert home.view["inside"] == "watching"
    home.blip("hall")
    home.blip("lounge")
    assert home.level == "entry"
    home.wait(45)
    assert home.tell("warning").params["after_door"] is False
    home.wait(30)
    assert home.level == "break_in"


def test_nothing_upstairs_means_only_doors_count_at_night():
    home = Home(NIGHT)
    assert home.view["inside"] == "doors"
    for _ in range(20):
        home.blip("hall")
        home.blip("lounge")
        home.wait(100)
    assert not home.tells and set(home.records) == {"moving_inside"}
    home.open("back")
    home.see("hall")
    home.wait(75)
    assert home.level == "break_in"
    home.press(Press.STOP)
    home.wait(700)
    assert home.view["inside"] == "doors"
    home.mode(AWAY)
    home.wait(130)
    assert home.view["inside"] == "watching"


def test_an_upstairs_sensor_added_at_night():
    home = Home(NIGHT)
    for has_upstairs, inside in ((True, "waiting"), (False, "doors")):
        home.config = dataclasses.replace(home.config, has_upstairs=has_upstairs)
        home.engine.reconfigure(home.config, T0 + home.t)
        assert home.view["inside"] == inside


def after_one_sign(**config) -> Home:
    home = Home(NIGHT, has_upstairs=True, **config)
    home.blip("lounge")
    home.wait(20)
    home.up()
    home.wait(10)
    return home


def test_more_inside_leaves_it_to_the_resident():
    home = after_one_sign()
    assert not home.view["incident"]["can_sound"]
    home.press(Press.SOUND_AGAIN)
    home.blip("lounge")
    assert home.tells == ["one_sign"], "the same device again"
    home.blip("hall")
    tell = home.tell("more_inside")
    assert tell.urgent and tell.speak and tell.buttons == (Press.ITS_ME, Press.SOUND_AGAIN)
    assert home.view["incident"]["can_sound"]
    home.blip("hall", device="other")
    assert home.tells.count("more_inside") == 1
    home.wait(500)
    assert not home.sirens
    home.press(Press.SOUND_AGAIN)
    assert home.level == "break_in" and len(home.all(SirenOn)) == 1
    home.wait(180)
    assert len(home.all(SirenOff)) == 1
    home.press(Press.STOP)
    assert home.level == "checking"


def test_its_me_after_more_inside():
    home = after_one_sign()
    home.blip("hall")
    home.press(Press.ITS_ME)
    assert home.level == "quiet" and home.view["inside"] == "let_off"
    assert home.press(Press.SOUND_AGAIN) == []
    home.blip("hall")
    home.blip("lounge")
    assert home.tells == ["one_sign", "more_inside"]


def test_more_inside_only_while_the_sign_is_recent():
    home = after_one_sign()
    home.wait(600)
    home.blip("hall")
    assert "more_inside" not in home.tells


@pytest.mark.parametrize("wait, tells", [(0, 1), (150, 0)])
def test_more_inside_with_pets_must_be_near_the_person(wait, tells):
    home = after_one_sign(movers=True)
    home.wait(wait)
    home.blip("hall", person=False)
    assert home.tells.count("more_inside") == tells


def test_its_me_in_a_warning():
    for mode, after, inside in ((NIGHT, "night", "let_off"), (AWAY, "off", "off")):
        home = Home(mode, has_upstairs=True)
        home.blip("hall")
        home.blip("lounge")
        home.wait(20)
        home.press(Press.ITS_ME)
        assert (home.view["mode"], home.view["inside"]) == (after, inside)
        assert home.all(Clear)
        home.blip("hall")
        home.blip("lounge")
        home.wait(100)
        assert not home.sirens


def test_just_arrived_gets_the_countdown_and_no_sirens(home):
    home.send(Arrived("Alex"))
    home.wait(300)
    home.blip("hall")
    home.blip("lounge")
    assert home.view["countdown"]["kind"] == "entry"
    home.wait(45)
    assert home.tells[-1] == "door_no_code"
    home.wait(100)
    home.blip("hall")
    home.blip("lounge")
    home.wait(45)
    assert not home.sirens and home.tells.count("entry") == 1
    home.wait(700)
    home.blip("hall")
    home.blip("lounge")
    assert home.level == "warning", "that arrival is long past"


def test_arrival_noticed_during_the_warning(home):
    home.blip("hall")
    home.blip("lounge")
    home.wait(20)
    home.send(Arrived("Alex"))
    home.wait(1000)
    assert not home.sirens and home.tells[-1] == "door_no_code"


def test_just_arrived_with_a_door_still_needs_the_code(home):
    home.send(Arrived("Alex"))
    home.open("front")
    home.see("hall")
    home.wait(45)
    assert home.level == "break_in"


def test_failed_device_confirms_nothing(home):
    home.see("hall")
    home.send(Device("hall_1", "hall", "Hall sensor", False))
    home.blip("lounge")
    assert home.level == "urgent"
    home.see("hall")
    assert home.level == "urgent"
    home.send(Device("hall_1", "hall", "Hall sensor", True))
    home.see("hall")
    assert home.level == "warning"


# Break-in


def test_sirens_stop_and_never_start_again(home):
    start = broken_in(home)
    for _ in range(60):
        home.wait(20)
        home.blip("hall")
        home.blip("lounge")
        home.open("front", False)
        home.open("front")
    assert home.times(SirenOn) == [start]
    assert home.times(SirenOff) == home.times(Record, "sirens_timed_out") == [start + 180]
    assert home.level == "break_in"
    home.wait(1799)
    assert home.level == "break_in"
    home.wait(1)
    assert home.level == "quiet" and home.view["inside"] == "watching"
    assert not home.all(Clear)


def test_pictures_for_the_first_minute(home):
    start = broken_in(home)
    home.wait(1000)
    shots = [t - start for t in home.times(Snapshot) if t >= start]
    assert sorted(set(shots)) == [0, 10, 20, 30, 40, 50]


def test_practice_does_everything_but_sound():
    real, practice = Home(AWAY), Home(AWAY, practice_until=T0 + 1e6)
    for home in (real, practice):
        broken_in(home)
    assert practice.tells == real.tells and practice.steps == real.steps
    assert not practice.sirens and practice.view["sirens"] is None
    [would] = [r for r in practice.all(Record) if r.practice]
    assert would.key == "would_sirens"
    assert not [r for r in real.all(Record) if r.practice]


def test_practice_ending_in_the_middle():
    home = Home(AWAY, practice_until=T0 + 750)
    broken_in(home)  # At 745.
    home.wait(1000)
    assert not home.sirens, "sirens don't start late"
    home = Home(AWAY, practice_until=T0 + 744)
    broken_in(home)
    assert home.all(SirenOn), "practice was over when the countdown was"


def test_sound_again_works_in_practice():
    home = Home(AWAY, practice_until=T0 + 1e6)
    broken_in(home)
    home.press(Press.STOP)
    home.press(Press.SOUND_AGAIN)
    assert len(home.all(SirenOn)) == 1 and home.level == "break_in"


def test_no_sirens_chosen():
    home = Home(AWAY, sounders=False)
    broken_in(home)
    home.press(Press.SOUND_AGAIN)
    assert "break_in" in home.tells and not home.sirens
    assert "would_sirens" not in home.records


def test_stop_then_all_ok(home):
    broken_in(home)
    home.wait(20)
    assert SirenOff() in home.press(Press.STOP)
    assert home.level == "checking"
    home.blip("hall")
    home.blip("lounge")
    assert home.level == "checking" and home.records[-1] == "moving_inside"
    home.press(Press.ALL_OK)
    assert home.view["mode"] == "off"
    home.wait(5000)
    assert len(home.all(SirenOn)) == len(home.all(SirenOff)) == 1


def test_stop_then_sound_again(home):
    broken_in(home)
    home.press(Press.STOP)
    home.wait(60)
    home.press(Press.SOUND_AGAIN)
    again = home.t
    home.wait(1000)
    assert home.times(SirenOn)[-1] == again and home.times(SirenOff)[-1] == again + 180


def test_stop_and_no_answer(home):
    broken_in(home)
    home.see("hall", False)
    home.press(Press.STOP)
    home.wait(599)
    assert home.level == "checking"
    home.wait(1)
    assert home.level == "quiet" and home.view["inside"] == "watching"
    home.blip("hall")
    assert home.tells[-1] == "one_sign"


def test_code_a_moment_too_late_stops_the_sirens(home):
    broken_in(home)
    home.wait(0.5)
    assert SirenOff() in home.press(Press.ITS_ME)
    assert home.level == "checking"
    home.press(Press.ITS_ME)
    assert home.level == "checking"


@pytest.mark.parametrize("press", [Press.ALL_OK, Press.SOUND_AGAIN, Press.ITS_ME])
def test_presses_with_nothing_going_on(home, press):
    assert home.press(press) == []


def test_hand_siren_during_a_break_in(home):
    start = broken_in(home)
    home.wait(10)
    home.press(Press.HAND_SIREN, "drive")
    home.wait(5)
    until = SirenOn(None, T0 + start + 180)
    assert home.press(Press.STOP_HAND_SIREN)[:2] == [SirenOff(), until], "it needs no code"
    home.press(Press.HAND_SIREN, "drive")
    home.wait(60)
    assert home.all(SirenOn)[-1] == until
    home.wait(1000)
    assert home.times(SirenOff)[-1] == start + 180


# Modes


@pytest.mark.parametrize("level", ["entry", "warning", "break_in", "checking"])
def test_mode_changes_at_every_serious_level(home, level):
    other = AWAY if home.view["mode"] == "night" else NIGHT
    if level == "warning":
        home.blip("hall")
        home.blip("lounge")
    elif level == "entry":
        home.open("back")
        home.see("hall")
    else:
        broken_in(home)
        if level == "checking":
            home.press(Press.STOP)
    assert home.level == level
    for mode in (OFF, other):
        assert home.mode(mode, automatic=True) == []
    home.mode(other)
    assert home.view["mode"] == other
    if level == "checking":
        assert home.level == "quiet"
    else:
        assert home.level == level, "no code was given"
        home.wait(45)
        assert len(home.all(SirenOn)) == 1
    home.mode(OFF)
    assert home.level == "quiet" and home.engine.wake_at() is None
    assert len(home.all(SirenOff)) == 1
    assert home.records.count("turned_off") == (level != "checking"), "it had ended before"


@pytest.mark.parametrize("level", ["seen", "lingering", "urgent"])
def test_automatic_change_goes_ahead_below_that(night, level):
    night.see("drive")
    night.wait({"seen": 5, "lingering": 60, "urgent": 200}[level])
    assert night.level == level
    night.mode(OFF, automatic=True)
    assert night.view["mode"] == "off"


def test_mode_change_ends_a_break_in_that_has_gone_quiet(home):
    broken_in(home)
    home.wait(200)
    home.mode(AWAY if home.view["mode"] == "night" else NIGHT)
    assert home.level == "quiet"


def test_no_siren_in_off():
    home = Home()
    home.open("back")
    for _ in range(5):
        home.blip("hall")
        home.blip("lounge")
        home.wait(50)
    assert not home.sirens and not home.tells


def test_never_sounds_outside_by_itself(home):
    for area in ("drive", "garden", "car", "front"):
        home.see(area)
    home.open("car")
    home.wait(5000)
    assert not home.sirens


def test_inside_area_taken_out_during_a_countdown(home):
    home.open("back")
    home.see("hall")
    areas = tuple(area for area in AREAS if area.kind is not Kind.INSIDE)
    home.config = dataclasses.replace(home.config, areas=areas)
    home._add(home.engine.reconfigure(home.config, T0 + home.t))
    home.wait(45)
    assert home.level == "break_in" and home.view["inside"] == "off"
