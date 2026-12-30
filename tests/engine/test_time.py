"""Late, early and repeated ticks, a corrected clock, and restarts at any moment."""

import dataclasses
import json
import random

import pytest
from lookout_rules.types import (
    LightRestore,
    Mode,
    Press,
    Seen,
    SirenOff,
    SirenOn,
    Snapshot,
    Tell,
)
from pretend import T0, Engine, Home

NIGHT, AWAY, OFF = Mode.NIGHT, Mode.AWAY, Mode.OFF


def test_early_and_repeated_ticks_do_nothing():
    home = Home(NIGHT)
    home.see("drive")
    for _ in range(50):
        assert home.engine.tick(T0 + home.t) == []
    home.wait(30)
    assert home.tells == ["lingering"]
    for _ in range(50):
        assert home.engine.tick(T0 + home.t) == []


def test_late_tick_says_only_the_latest_outside():
    home = Home(NIGHT)
    home.see("drive")
    home.late(600)
    assert home.tells == ["still_there"]


def test_very_late_break_in_is_told_but_not_sounded():
    home = Home(AWAY)
    home.open("back")
    home.see("hall")
    home.late(600)
    assert home.tells == ["entry", "break_in"] and not home.sirens
    assert len([t for t in home.times(Snapshot) if t == home.t]) == 2, "one picture of each area"
    home.wait(100)
    assert not home.sirens


def test_a_little_late_break_in_still_sounds_for_what_is_left():
    home = Home(AWAY)
    start = home.t
    home.open("back")
    home.see("hall")
    home.late(60)
    assert home.all(SirenOn) == [SirenOn(None, T0 + start + 225)]
    home.wait(1000)
    assert home.times(SirenOff) == [start + 225]


def test_late_siren_off():
    home = Home(AWAY)
    home.open("back")
    home.see("hall")
    home.wait(45)
    home.late(4000)
    assert len(home.all(SirenOff)) == 1 and home.level == "quiet"


def test_code_while_the_caller_was_stuck_never_sounds():
    home = Home(AWAY)
    home.open("back")
    home.see("hall")
    home.t += 60  # Nobody ticked.
    home.press(Press.ITS_ME)
    assert not home.sirens and home.view["mode"] == "off"


def test_events_between_late_ticks_are_in_order():
    """Without any tick at all, events alone must do the same, only later."""
    on_time, late = Home(NIGHT), Home(NIGHT)
    for home in (on_time, late):
        for wait, area, on in ((0, "drive", True), (35, "drive", False), (400, "garden", True)):
            home.wait(wait) if home is on_time else setattr(home, "t", home.t + wait)
            home.see(area, on)
    assert on_time.records == late.records == ["seen", "lingering", "left", "seen"]
    assert [a.incident for a in on_time.all(Tell)] == [a.incident for a in late.all(Tell)]


def test_wake_at_names_every_deadline():
    """Looking only when told to gives the same as looking all the time.

    Every half second, because movement counts at half the speed of a person.
    """
    for seed in range(5):
        homes = [Home(NIGHT, has_upstairs=True), Home(NIGHT, has_upstairs=True)]
        for home in homes:
            rng = random.Random(seed)
            for _ in range(150):
                wait = rng.choice((1, 5, 20, 45, 120, 400))
                if home is homes[0]:
                    home.wait(wait)
                else:
                    for _ in range(wait * 2):
                        home.late(0.5)
                something(home, rng)
        assert homes[0].log == homes[1].log


def something(home: Home, rng: random.Random) -> None:
    area = rng.choice(("drive", "garden", "car", "front", "hall", "lounge"))
    match rng.randrange(12):
        case 0:
            home.open(rng.choice(("front", "back", "car")), rng.random() < 0.6)
        case 1:
            home.up(rng.random() < 0.5)
        case 2:
            home.press(rng.choice(list(Press)), "drive")
        case 3:
            home.mode(rng.choice(list(Mode)), rng.random() < 0.5)
        case _:
            home.see(area, rng.random() < 0.6, rng.random() < 0.5)


@pytest.mark.parametrize("back", [60, 3600, 90_000])
def test_clock_put_back_changes_nothing_else(back):
    """Every deadline moves with the clock, whatever is in progress."""
    for seed in range(40):
        plain, moved = Home(NIGHT), Home(NIGHT)
        rng = random.Random(seed)
        for home in (plain, moved):
            rng = random.Random(seed)
            for _ in range(rng.randrange(5, 60)):
                home.wait(rng.choice((1, 5, 20, 45)))
                something(home, rng)
        plain.log.clear()
        moved.log.clear()
        state = json.dumps(moved.engine.memory())
        after = moved.engine.tick(T0 + moved.t - back)
        assert after == [], state
        moved.t -= back
        plain.wait(5000)
        moved.wait(5000)
        assert [(t + back, type(a)) for t, a in moved.log] == [(t, type(a)) for t, a in plain.log]


def test_small_clock_steps_are_ignored():
    home = Home(AWAY)
    home.open("back")
    ends = home.engine.wake_at()
    home.engine.tick(T0 + home.t - 2)
    assert home.engine.wake_at() == ends


# Restarts


def test_restart_mid_siren():
    home = Home(AWAY)
    home.open("back")
    home.see("hall")
    home.wait(60)
    actions = home.restart(90)
    assert actions[0] == SirenOff() and "restarted" in home.records
    assert home.level == "break_in"
    home.wait(1000)
    assert len(home.all(SirenOn)) == 1
    home.press(Press.STOP)
    assert home.level == "checking"


def test_restart_mid_hand_siren():
    home = Home()
    home.press(Press.HAND_SIREN, "drive")
    assert home.restart(20)[0] == SirenOff()


@pytest.mark.parametrize("down", [10, 100, 10_000])
@pytest.mark.parametrize("kind", ["entry", "warning"])
def test_restart_mid_countdown(kind, down):
    home = Home(AWAY)
    home.open("back") if kind == "entry" else home.blip("hall")
    home.blip("lounge")
    assert home.level == kind
    home.wait(5)
    actions = home.restart(down)
    [tell] = [a for a in actions if isinstance(a, Tell)]
    assert tell.key == "restarted_during" and tell.urgent
    assert (actions[0] == SirenOff()) == (down > 40), "they may have started"
    home.wait(1000)
    assert not home.all(SirenOn)


def test_still_caught_just_after_a_restart():
    for mode in (NIGHT, AWAY):
        home = Home(mode, has_upstairs=True)
        home.restart(90)
        home.wait(61)
        home.blip("hall")
        home.blip("lounge")
        home.wait(30)
        assert home.level == "break_in" and len(home.all(SirenOn)) == 1
        home = Home(mode, has_upstairs=True)
        home.restart(90)
        home.open("back")
        home.see("hall")
        home.wait(45)
        assert home.level == "break_in", "a door counts straight away"


def test_away_waits_a_minute_after_a_restart():
    home = Home(AWAY)
    home.restart(90)
    home.blip("hall")
    home.blip("lounge")
    assert not home.tells


def test_restart_keeps_mode_hold_practice_and_let_off():
    home = Home(NIGHT, has_upstairs=True, practice_until=T0 + 9999)
    home.up()
    home.press(Press.GOING_OUT)
    before = home.view
    home.restart(100)
    for key in ("mode", "hold_until", "practice_until", "inside"):
        assert home.view[key] == before[key]
    home.see("drive")
    home.wait(400)
    assert not home.tells
    home.wait(600)
    assert home.view["inside"] == "watching"


def test_restart_with_someone_outside():
    home = Home(NIGHT)
    home.see("drive")
    home.wait(25)
    home.late(0)
    home.restart(10)
    home.see("drive")
    home.wait(10)
    assert home.tells == ["lingering"], "the count goes on"
    home.restart(5000)
    assert home.all(LightRestore) and home.records[-1] == "left" and home.level == "quiet"


def test_door_opened_after_a_restart_counts_though_it_was_open_before():
    home = Home()
    home.open("back")
    home.mode(NIGHT)
    home.restart(100)
    home.open("back")  # The caller says so only after it has seen it closed.
    assert home.level == "entry"


def test_fault_is_not_told_again_after_a_restart():
    from lookout_rules.types import Device

    bad = Device("hall_1", "hall", "Hall sensor", False)
    home = Home(AWAY)
    home.send(bad)
    home.restart(100)
    home.send(bad)
    assert home.tells == ["fault"]
    home.restart(100)
    home.wait(61)
    home.see("hall")
    assert home.tells[-1] == "one_sign", "it's plainly working again"


@pytest.mark.parametrize("memory", [{}, {"mode": "night"}, {"now": "x", "tracks": 3}, {"now": 1}])
def test_unreadable_memory_starts_safely(memory):
    engine = Engine(Home().config, memory, T0)
    engine.start(T0)
    assert engine.handle(Seen("drive", "cam", True, True), T0 + 1)


def test_start_is_implied_and_happens_once():
    home = Home(AWAY)
    home.open("back")
    home.see("hall")
    engine = Engine(home.config, home.engine.memory(), T0 + home.t + 100)
    assert engine.wake_at() <= T0 + home.t + 100
    actions = engine.tick(T0 + home.t + 100)
    assert actions[0] == SirenOff() and not [a for a in actions if isinstance(a, SirenOn)]
    assert engine.start(T0 + home.t + 100) == []


def test_new_home_has_nothing_to_start():
    home = Home()
    assert home.engine.start(T0) == [] and home.engine.wake_at() is None


def test_restart_at_any_moment_is_safe():
    """Whatever was going on, a restart sounds nothing, and the rest still works."""
    for seed in range(300):
        rng = random.Random(seed)
        home = Home(rng.choice((NIGHT, AWAY)), has_upstairs=rng.random() < 0.5)
        for _ in range(rng.randrange(60)):
            home.wait(rng.choice((1, 5, 20, 45)))
            something(home, rng)
        sounding = home.view["sirens"]
        actions = home.restart(rng.choice((0, 30, 90, 4000)))
        assert not [a for a in actions if isinstance(a, SirenOn)]
        if sounding:
            assert actions[0] == SirenOff()
        assert home.view["sirens"] is None
        assert home.engine.memory() == json.loads(json.dumps(home.engine.memory()))
        for _ in range(30):
            something(home, rng)
            home.wait(20)


def test_reconfigure_at_any_moment_is_safe():
    for seed in range(300):
        rng = random.Random(seed)
        home = Home(rng.choice((NIGHT, AWAY)), has_upstairs=rng.random() < 0.5)
        for _ in range(rng.randrange(60)):
            home.wait(rng.choice((1, 5, 20, 45)))
            something(home, rng)
        areas = tuple(a for a in home.config.areas if rng.random() < 0.5)
        home.config = dataclasses.replace(home.config, areas=areas)
        home._add(home.engine.reconfigure(home.config, T0 + home.t))
        for _ in range(30):
            something(home, rng)
            home.wait(20)
        gone = {"drive", "garden", "car", "front", "back", "hall", "lounge"} - {a.id for a in areas}
        assert not gone & set(home.engine.memory()["tracks"])
