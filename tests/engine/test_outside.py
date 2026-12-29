"""Outside areas, holds, quietening, cars and the hand siren."""

import dataclasses

import pytest
from lookout_rules.types import (
    Arrived,
    CarHome,
    Clear,
    LightFlash,
    LightOn,
    LightRestore,
    Mode,
    ModeIs,
    Press,
    Quieten,
    Record,
    Seen,
    SirenOff,
    SirenOn,
    Snapshot,
    Step,
    Tell,
)
from pretend import AREAS, T0, Home

NIGHT, AWAY, OFF = Mode.NIGHT, Mode.AWAY, Mode.OFF


@pytest.fixture
def night() -> Home:
    return Home(NIGHT)


def test_off_only_records():
    home = Home()
    for area in ("drive", "car", "front", "hall"):
        home.see(area)
    home.open("car")
    home.open("front")
    home.wait(5000)
    assert {type(action) for _, action in home.log} == {Record, Snapshot}
    assert "hall" not in [shot.area for shot in home.all(Snapshot)]
    assert home.engine.wake_at() is None


def test_area_not_watched_in_this_mode_only_records():
    areas = tuple(dataclasses.replace(a, modes=frozenset({AWAY})) for a in AREAS)
    home = Home(NIGHT, areas=areas)
    home.see("drive")
    home.open("back")
    home.see("hall")
    home.see("lounge")
    home.wait(900)
    assert {type(action) for _, action in home.log} == {Record, Snapshot}


def test_staying_goes_through_both_alerts_once(night):
    start = night.t
    first = night.see("drive")
    assert [type(a) for a in first] == [LightOn, Snapshot, Record, Step]
    assert night.level == "seen"
    night.wait(1000)
    assert night.times(Tell) == [start + 30, start + 120]
    assert night.tells == ["lingering", "still_there"]
    lingering, still = night.all(Tell)
    assert lingering.speak and not lingering.urgent and not lingering.backup
    assert lingering.buttons == (Press.FINE, Press.HAND_SIREN)
    assert still.speak and still.urgent and still.backup
    assert night.times(LightFlash) == [start + 120]
    assert len(night.all(Snapshot)) == 3
    assert night.steps == ["seen", "first", "second"]
    assert night.level == "urgent"
    night.see("drive", False)
    night.wait(300)
    assert night.steps[-1] == "over"
    assert night.all(LightRestore) and night.all(Clear)
    left = [r for r in night.all(Record) if r.key == "left"]
    assert left[0].params == {"seconds": 1000, "person": True}
    assert night.level == "quiet"
    assert not night.sirens


def test_passing_by_tells_nobody(night):
    night.see("drive")
    night.wait(29)
    night.see("drive", False)
    night.wait(1000)
    assert not night.tells
    assert night.records == ["seen", "left"]


def test_no_hand_siren_button_or_speech_when_not_wanted():
    home = Home(AWAY)
    home.see("garden")
    home.wait(130)
    lingering, still = home.all(Tell)
    assert lingering.buttons == (Press.FINE,)
    assert not lingering.speak and not still.speak


def test_movement_takes_twice_as_long(night):
    start = night.t
    night.see("drive", person=False)
    night.wait(1000)
    assert night.times(Tell) == [start + 60, start + 240]


def test_movement_then_a_person_is_in_between(night):
    start = night.t
    night.see("drive", person=False, device="pir")
    night.wait(40)
    night.see("drive", device="cam")
    night.wait(100)
    assert night.times(Tell, "lingering") == [start + 50]


def test_short_gap_counts_and_nothing_fires_during_it(night):
    start = night.t
    night.see("drive")
    night.wait(25)
    night.see("drive", False)
    night.wait(19)
    assert not night.tells
    night.see("drive")
    assert night.times(Tell) == [start + 44]


def test_person_gap_with_movement_going_on_still_counts_in_full(night):
    start = night.t
    night.see("drive", person=False, device="pir")
    night.see("drive", device="cam")
    night.wait(10)
    night.see("drive", False, device="cam")
    night.wait(10)
    night.see("drive", device="cam")
    night.wait(50)
    assert night.times(Tell) == [start + 30]


def test_long_gap_pauses_then_continues(night):
    night.see("drive")
    night.wait(20)
    night.see("drive", False)
    night.wait(299)
    night.see("drive")
    back = night.t
    night.wait(50)
    assert night.times(Tell) == [back + 10]
    assert night.records.count("seen") == 1


def test_after_resume_seconds_it_is_a_new_track(night):
    night.see("drive")
    night.wait(20)
    night.see("drive", False)
    night.wait(300)
    night.see("drive")
    back = night.t
    night.wait(50)
    assert night.times(Tell) == [back + 30]
    assert night.records.count("seen") == 2


def test_repeated_on_changes_nothing(night):
    start = night.t
    night.see("drive")
    for _ in range(10):
        night.wait(5)
        assert not [a for a in night.see("drive") if not isinstance(a, Tell)]
    assert night.times(Tell) == [start + 30]


def test_two_areas_are_one_incident_with_their_own_counts(night):
    start = night.t
    night.see("drive")
    night.wait(10)
    night.see("garden")
    night.wait(35)
    assert night.times(Tell) == [start + 30, start + 40]
    assert len({tell.incident for tell in night.all(Tell)}) == 1
    night.see("drive", False)
    night.wait(300)
    assert not night.all(Clear), "someone is still in the garden"
    night.see("garden", False)
    night.wait(300)
    assert len(night.all(Clear)) == 1


def test_moving_on_keeps_the_larger_count(night):
    night.see("drive")
    night.wait(25)
    night.see("drive", False)
    night.wait(3)
    night.see("garden")
    there = night.t
    night.wait(20)
    assert night.times(Tell) == [there + 5]
    assert night.tell("lingering").area == "garden"


def test_moving_on_through_an_overlap_keeps_it_too(night):
    start = night.t
    night.see("drive")
    night.wait(25)
    night.see("garden")
    night.wait(2)
    night.see("drive", False)
    night.wait(100)
    assert night.times(Tell, "lingering") == [start + 30]
    assert night.tell("lingering").area == "garden"


def test_car_area_and_doorbell_act_like_the_front(night):
    for area in ("car", "front"):
        home = Home(NIGHT)
        home.see(area)
        home.wait(130)
        assert home.tells == ["lingering", "still_there"]


# Holds


@pytest.mark.parametrize("why", [Press.FINE, Press.GOING_OUT, "arrived"])
def test_hold_keeps_quiet_then_counts_from_zero(night, why):
    start = night.t
    night.send(Arrived("Sam")) if why == "arrived" else night.press(why)
    night.wait(10)
    night.see("drive")
    night.wait(589)
    assert night.steps == ["seen"] and not night.tells
    assert night.all(LightOn) and night.all(Snapshot)
    night.wait(200)
    assert night.times(Tell) == [start + 630, start + 720]


def test_fine_ends_the_incident_and_later_starts_afresh(night):
    night.see("drive")
    night.wait(40)
    night.press(Press.FINE)
    pressed = night.t
    assert night.all(Clear) and night.level == "quiet" and night.steps[-1] == "over"
    night.wait(620)
    assert night.tells == ["lingering"]
    night.wait(10)
    assert night.times(Tell)[1:] == [pressed + 630], "still standing there, never went away"


def test_quieten(night):
    night.see("drive")
    night.send(Quieten("drive"))
    night.wait(130)
    lingering, still = night.all(Tell)
    assert not lingering.speak
    assert not (still.speak or still.urgent or still.backup)
    assert not night.all(LightFlash)
    assert night.level == "lingering"
    night.see("drive", False)
    night.wait(300)
    night.see("drive")
    night.wait(30)
    assert night.all(Tell)[-1].speak, "only the track it was about"


def test_quieten_with_nobody_there_does_nothing(night):
    assert night.send(Quieten("drive")) == []


# Car


def test_car_opened(night):
    night.open("car")
    tell = night.tell("car_opened")
    assert tell.urgent and tell.speak
    assert night.all(LightFlash) and night.all(Snapshot) and night.level == "urgent"
    assert night.view["incident"]["area"] == "car"
    night.open("car", False)
    night.wait(299)
    night.open("car", device="boot")
    assert night.tells == ["car_opened"]
    night.wait(2)
    assert night.level == "quiet" and night.all(LightRestore)
    assert not night.all(Clear), "the notification is there in the morning"
    night.open("car")
    assert night.tells == ["car_opened"] * 2


@pytest.mark.parametrize("home_, told", [(False, 0), (None, 1), (True, 1)])
def test_car_only_when_it_may_be_here(night, home_, told):
    night.send(CarHome("car", False))
    night.send(CarHome("car", home_))
    night.open("car")
    assert len(night.tells) == told


def test_holds_and_the_car(night):
    night.press(Press.FINE)
    night.open("car")
    assert night.tells == ["car_opened"]
    for hold in ("going_out", "arrived", "indoors"):
        home = Home(NIGHT, settle=hold != "indoors")
        if hold == "going_out":
            home.press(Press.GOING_OUT)
        elif hold == "arrived":
            home.send(Arrived("Sam"))
        else:
            home.blip("hall")
            home.open("front")
        home.press(Press.FINE)
        home.open("car")
        assert "car_opened" not in home.tells, hold
        assert home.records[-1] == "opened"


def test_alerts_on_ends_a_hold_now(night):
    assert night.press(Press.ALERTS_ON) == []
    night.press(Press.GOING_OUT)
    night.see("drive")
    night.wait(100)
    night.press(Press.ALERTS_ON)
    start = night.t
    assert night.view["hold_until"] is None and night.records[-1] == "alerts_on"
    night.open("car")
    night.wait(30)
    assert night.times(Tell) == [start, start + 30], "the count starts from zero"


# Hand siren


@pytest.mark.parametrize("mode", list(Mode))
def test_hand_siren_in_every_mode_and_in_practice(mode):
    home = Home(mode, practice_until=T0 + 1e6)
    home.press(Press.HAND_SIREN, "drive")
    start = home.t
    assert home.all(SirenOn) == [SirenOn("drive", T0 + start + 60)]
    assert home.view["sirens"]["area"] == "drive"
    home.wait(100)
    assert home.times(SirenOff) == [start + 60]


def test_hand_siren_stopped_and_refused(night):
    night.press(Press.HAND_SIREN, "garden")
    night.press(Press.HAND_SIREN)
    night.press(Press.HAND_SIREN, "nowhere")
    assert not night.log
    night.press(Press.HAND_SIREN, "drive")
    night.wait(5)
    assert SirenOff() in night.press(Press.STOP_HAND_SIREN)
    night.wait(100)
    assert len(night.all(SirenOff)) == 1


# Modes and devices


def test_already_there_when_turned_on_counts_from_the_next_time():
    home = Home()
    home.see("drive")
    home.mode(NIGHT)
    home.wait(1000)
    assert not home.tells
    home.see("drive", False)
    home.see("drive")
    home.wait(30)
    assert home.tells == ["lingering"]


def test_off_ends_everything(night):
    night.see("drive")
    night.open("car")
    night.wait(40)
    actions = night.mode(OFF)
    assert ModeIs(OFF, "Sam") in actions
    assert len([a for a in actions if isinstance(a, Clear)]) == 2
    assert {a.area for a in actions if isinstance(a, LightRestore)} == {"drive", "car"}
    assert night.level == "quiet" and night.engine.wake_at() is None
    assert SirenOff() not in actions
    assert night.mode(OFF) == []


def test_night_to_away_keeps_only_what_is_still_watched():
    areas = tuple(
        dataclasses.replace(a, modes=frozenset({NIGHT})) if a.id == "garden" else a for a in AREAS
    )
    home = Home(NIGHT, areas=areas)
    home.see("drive")
    home.see("garden")
    home.wait(10)
    home.mode(AWAY)
    home.wait(20)
    assert [tell.area for tell in home.all(Tell)] == ["drive"]


def test_faults_are_told_once_in_every_mode():
    from lookout_rules.types import Device

    for mode in Mode:
        home = Home(mode)
        bad = Device("hall_1", "hall", "Hall sensor", False)
        home.send(bad)
        home.send(bad)
        tell = home.tell("fault")
        assert not tell.urgent and not tell.speak and tell.params["name"] == "Hall sensor"
        home.send(dataclasses.replace(bad, ok=True))
        assert home.records[-1] == "fault_over"
        assert home.send(dataclasses.replace(bad, ok=True)) == []
        home.send(bad)
        assert len(home.tells) == 2


def test_failed_camera_stops_the_count(night):
    from lookout_rules.types import Device

    night.see("drive")
    night.wait(10)
    night.send(Device("drive_1", "drive", "Camera", False))
    night.wait(1000)
    assert night.tells == ["fault"] and night.records[-1] == "left"
    assert night.send(Seen("drive", "drive_1", True, True)) == [], "it isn't answering"


def test_removed_area_is_let_go(night):
    night.see("drive")
    night.press(Press.HAND_SIREN, "drive")
    config = dataclasses.replace(night.config, areas=AREAS[1:])
    actions = night.engine.reconfigure(config, T0 + night.t)
    assert SirenOff() in actions and LightRestore("drive") in actions
    assert any(isinstance(a, Clear) for a in actions)
    assert night.engine.wake_at() is None and night.level == "quiet"
    assert night.see("drive") == []
