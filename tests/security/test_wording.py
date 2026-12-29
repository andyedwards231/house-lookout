"""What people read and hear."""

from __future__ import annotations

import pytest
from conftest_d import mock_bluetooth_adapters  # noqa: F401

from custom_components.house_lookout import wording
from custom_components.house_lookout.engine.types import Area, Kind, Level, Mode, Press

DRIVE = Area("k1", "Driveway", Kind.FRONT)
HALL = Area("k2", "Hall", Kind.INSIDE)
CAR = Area("k3", "Sam’s car", Kind.CAR)

# Part 2 and part 6 of the contract.
TELL = (
    "lingering still_there car_opened entry door_no_code left_open one_sign warning break_in fault "
    "went_out more_inside pet_or_person restarted_during quieter everyone_out welcome_home car_unlocked practice_over low_battery"
).split()
RECORD = (
    "seen left went_out welcome moving_inside would_sirens sirens_timed_out mode fault_over "
    "restarted break_in fault hand_siren opened alerts_on stop all_ok sound_again its_me fine "
    "going_out stop_hand_siren"
).split()


@pytest.mark.parametrize("area", [None, DRIVE, HALL, CAR])
@pytest.mark.parametrize("params", [{}, {"seconds": 30, "name": "Back door", "by": "Sam"}])
def test_every_sentence_can_be_read(area, params):
    for key in TELL:
        words = wording.message(key, params, area)
        check(words.title, words.message)
        check(words.speech)
        assert "’" not in words.speech
        check(wording.history(key, params, area))
    for key in RECORD:
        assert key in wording._HISTORY
        check(wording.history(key, params, area))
    for level in Level:
        for mode in Mode:
            check(*wording.headline(level, mode, area, params))


def check(*texts):
    for text in texts:
        assert "  " not in text and " ." not in text and " ," not in text, text
        assert not set("{}—–_'") & set(text.replace("'", "")), text
        assert text[:1] == text[:1].upper()
        assert "intruder" not in text.lower()


def test_every_key_is_there():
    assert set(TELL) <= set(wording._MESSAGES)
    assert set(TELL) <= set(wording._HISTORY)
    assert set(Press) == set(wording.BUTTONS)
    assert (
        wording.message("something_new", {}, HALL).title == "Lookout noticed something in the hall"
    )
    assert wording.history("something_new") == "Something was noticed"


@pytest.mark.parametrize(
    ("name", "kind", "text"),
    [
        ("Driveway", Kind.FRONT, "on the driveway"),
        ("Back garden", Kind.PRIVATE, "in the back garden"),
        ("Front door", Kind.WAY_IN, "by the front door"),
        ("Sam’s car", Kind.CAR, "by Sam’s car"),
        ("The shed", Kind.PRIVATE, "in the shed"),
        ("Playroom", Kind.INSIDE, "in the playroom"),
        ("CCTV corner", Kind.FRONT, "by the CCTV corner"),
        ("", Kind.FRONT, ""),
    ],
)
def test_where(name, kind, text):
    assert wording.place(Area("k", name, kind)) == text


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (1, "1 second"),
        (45, "45 seconds"),
        (60, "1 minute"),
        (90, "90 seconds"),
        (120, "2 minutes"),
        (3600, "1 hour"),
        (5400, "1 hour 30 minutes"),
    ],
)
def test_how_long(seconds, text):
    assert wording.how_long(seconds) == text


def test_says_no_more_than_is_known():
    assert "Someone" not in "".join(
        wording.message("still_there", {"person": False}, DRIVE).__getattribute__(each)
        for each in ("title", "message", "speech")
    )
    words = wording.message("break_in", {}, HALL)
    assert "sirens" not in (words.message + words.speech).lower()
    assert "The sirens are on." in wording.message("break_in", {"sirens": True}, HALL).message


def test_entity_ids_are_never_shown():
    params = {"device": "binary_sensor.back_door", "names": ["lock.a", "lock.b"]}
    assert wording.message("entry", params).title == "A door opened"
    names = {"binary_sensor.back_door": "Back door", "lock.a": "Hall lock"}
    assert wording.named(params, names.get) == {"device": "Back door", "names": ["Hall lock", None]}
    assert wording.message("fault", {"names": ["Hall lock", None]}).title == (
        "Hall lock isn’t working"
    )
    assert wording.message("left_open", {"names": ["Back door", "Bay window", "Loft"]}).title == (
        "Back door, Bay window and Loft are open"
    )


@pytest.mark.parametrize(
    ("mine", "area", "said"),
    [
        ("Look at the {area} now", DRIVE, "Look at the driveway now"),
        ("The {area} was opened", CAR, "Sam's car was opened"),
        ("{area}: look", DRIVE, "Driveway: look"),
        ("the {area}", None, "The house"),
        ("  Just   this ", DRIVE, "Just this"),
        (
            "Look {place} {} {area.x} {area!r} {area",
            DRIVE,
            "Look {place} {} {area.x} {area!r} {area",
        ),
        ("Look } at {{area}}", DRIVE, "Look } at {Driveway}"),
        ("", DRIVE, None),
        (7, DRIVE, None),
    ],
)
def test_own_wording(mine, area, said):
    usual = wording.message("lingering", {}, area)
    words = wording.message("lingering", {}, area, {"lingering": mine})
    assert words.speech == (said or usual.speech)
    assert words.message == usual.message


def test_own_wording_only_where_it_is_offered():
    assert wording.message("left_open", own={"left_open": "Hello"}).speech != "Hello"


def test_default_speech_can_be_shown_and_used():
    assert set(wording.SPOKEN) == set(wording.OWN_KEYS)
    assert wording.SPOKEN["lingering"] == (
        "Someone is by the {area}, and they've been there for a while."
    )
    assert wording.SPOKEN["car_opened"].startswith("The {area} was opened")
    for key, sentence in wording.SPOKEN.items():
        said = wording.message(key, {}, CAR, {key: sentence}).speech
        assert "{" not in said and "the Sam" not in said


def test_no_door_is_mentioned_when_there_was_none():
    assert wording.message("entry", {"seconds": 45}, HALL).speech == (
        "There is movement in the hall. Please put in your code within 45 seconds."
    )
    for text in (
        wording.message("door_no_code", {}, HALL).speech,
        wording.history("door_no_code", {}, HALL),
        wording.headline(Level.ENTRY, Mode.NIGHT, HALL)[1],
    ):
        assert "door" not in text


def test_a_warning_after_a_door_says_so():
    """More than one sensor hasn't noticed anything then."""
    params = {"seconds": 30, "name": "Back door", "after_door": True}
    words = wording.message("warning", params)
    assert words.title == "Back door opened, and no code"
    assert words.speech == (
        "A door was opened and nobody put in the code. If it's you, put it in within 30 seconds."
    )
    assert "sensor" not in words.message + wording.history("warning", params)
    assert "sensor" in wording.message("warning", {**params, "after_door": False}).message


def test_leaving_and_other_openings():
    params = {"name": "Boot"}
    assert wording.history("went_out", params, CAR) == (
        "Sam’s car was opened as someone was leaving"
    )
    assert wording.history("opened", params, CAR) == "Boot opened"
    assert wording.message("went_out", {"name": "Back door"}).title == "Back door opened"
    assert not wording.message("went_out").speech and not wording.message("pet_or_person").speech


def test_headlines():
    assert wording.headline(Level.QUIET, Mode.NIGHT, params={"alerts": 0}) == (
        "All quiet",
        "Nobody has stayed outside tonight.",
    )
    assert "1 alert tonight" in wording.headline(Level.QUIET, Mode.NIGHT, params={"alerts": 1})[1]
    assert wording.headline(Level.QUIET, Mode.OFF)[0] == "Lookout is off"
    assert wording.headline(Level.SEEN, Mode.NIGHT, DRIVE)[0] == "Someone is on the driveway"
    assert wording.headline(Level.URGENT, Mode.AWAY, HALL)[1] == (
        "Something was noticed in the hall. Look at the cameras."
    )
    assert wording.history("mode", {"mode": Mode.NIGHT, "by": "Sam"}) == "Turned to Night by Sam"
