"""What devices say, turned into events."""
# ruff: noqa: F401, F811 - fixtures are imported by name

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, State
from homeassistant.helpers import entity_registry as er

from custom_components.house_lookout.engine.types import Device, Opened, Seen, Upstairs
from custom_components.house_lookout.watch import Watch, read_sensor
from tests.security.conftest_c import area, home, mock_bluetooth_adapters, settings

DRIVE = "binary_sensor.drive"
DOOR = "binary_sensor.back_door"


class Watching:
    """A Watch and the events it has sent."""

    def __init__(self, home, **chosen):
        self.events = []
        self.watch = Watch(home.hass, settings(**chosen), self.events.append)
        self.watch.start()

    def new(self):
        events, self.events[:] = list(self.events), []
        return events


@pytest.fixture
def begin(home):
    started = []

    def begin(**chosen):
        started.append(Watching(home, **chosen))
        return started[-1]

    yield begin
    for watching in started:
        watching.watch.stop()


@pytest.fixture
def house(home, begin):
    """A drive with one sensor and a back door, both quiet."""
    drive = home.add(DRIVE, device="Drive sensor")
    door = home.add(DOOR, device="Back door sensor")
    watching = begin(
        areas=[area("front", "Drive", movement=[drive]), area("way_in", "Back", opens=[door])]
    )
    watching.drive = er.async_get(home.hass).async_get(DRIVE).device_id
    watching.door = er.async_get(home.hass).async_get(DOOR).device_id
    return watching


async def restart(home):
    """Home Assistant finishes starting."""
    home.hass.set_state(CoreState.running)
    home.hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await home.hass.async_block_till_done()


@pytest.mark.parametrize(
    ("entity_id", "state", "on"),
    [
        ("binary_sensor.a", "on", True),
        ("binary_sensor.a", "off", False),
        ("lock.a", "unlocked", True),
        ("lock.a", "open", True),
        ("lock.a", "locked", False),
        ("lock.a", "locking", None),
        ("lock.a", "unlocking", None),
        ("lock.a", "jammed", None),
        ("cover.a", "open", True),
        ("cover.a", "opening", True),
        ("cover.a", "closing", True),
        ("cover.a", "closed", False),
    ],
)
def test_read_sensor(entity_id, state, on):
    assert read_sensor(State(entity_id, state)) is on


async def test_start_says_what_is_fine_and_closed(house):
    assert house.new() == [
        Opened("back", house.door, False),
        Device(house.drive, "drive", "Drive sensor", True),
        Device(house.door, "back", "Back door sensor", True),
    ]


async def test_seen_and_opened(home, house):
    house.new()
    home.say(DRIVE, "on")
    home.say(DRIVE, "on", battery=5)
    home.say(DOOR, "on")
    home.say(DOOR, "off")
    home.say(DRIVE, "off")
    assert house.new() == [
        Seen("drive", house.drive, True),
        Opened("back", house.door, True),
        Opened("back", house.door, False),
        Seen("drive", house.drive, False),
    ]


async def test_a_camera_is_one_device_and_a_person_stays_a_person(home, begin):
    person = home.add("binary_sensor.hall_person", device="Hall camera")
    moving = home.add("binary_sensor.hall_moving", device="Hall camera")
    watching = begin(areas=[area("inside", "Hall", people=[person], movement=[moving])])
    watching.new()
    home.say("binary_sensor.hall_moving", "on")
    home.say("binary_sensor.hall_person", "on")
    home.say("binary_sensor.hall_person", "off")
    home.say("binary_sensor.hall_moving", "off")
    events = watching.new()
    assert [(event.on, event.person) for event in events] == [
        (True, False),
        (True, True),
        (False, False),
    ]
    assert len({event.device for event in events}) == 1


async def test_one_entity_in_two_areas_and_upstairs(home, begin):
    shared = home.add("binary_sensor.stairs")
    watching = begin(
        areas=[
            area("inside", "Hall", movement=[shared]),
            area("way_in", "Porch", people=[shared], opens=[shared]),
        ],
        upstairs=[shared],
    )
    watching.new()
    home.say("binary_sensor.stairs", "on")
    events = watching.new()
    device = shared["id"]
    assert len(events) == 4
    assert set(events) == {
        Opened("porch", device, True),
        Seen("hall", device, True),
        Seen("porch", device, True, person=True),
        Upstairs(True, device),
    }


async def test_two_doors_on_one_device_are_told_apart(home, begin):
    boot = home.add("binary_sensor.boot", device="Car")
    lock = home.add("lock.car", "locked", device="Car")
    watching = begin(areas=[area("car", "Car", opens=[boot, lock])])
    watching.new()
    home.say("lock.car", "unlocking")
    assert watching.new() == []
    home.say("lock.car", "unlocked")
    home.say("binary_sensor.boot", "on")
    assert watching.new() == [Opened("car", lock["id"], True), Opened("car", boot["id"], True)]
    assert watching.watch.name(boot["id"]) == "Boot"


async def test_back_again_already_on_counts_after_its_next_off(home, house):
    house.new()
    for entity_id in (DRIVE, DOOR):
        for silent in ("unavailable", "unknown"):
            home.say(entity_id, silent)
            home.say(entity_id, "on")
            home.say(entity_id, "on", battery=5)
    assert house.new() == []
    home.say(DOOR, "off")
    home.say(DOOR, "on")
    assert Opened("back", house.door, True) in house.new()


async def test_a_short_dropout_changes_nothing(home, house):
    home.say(DRIVE, "on")
    house.new()
    home.say(DRIVE, "unavailable")
    await home.wait(15)
    home.say(DRIVE, "on")
    await home.wait(30)
    assert house.new() == []
    home.say(DRIVE, "off")
    assert house.new() == [Seen("drive", house.drive, False)]


async def test_a_silent_sensor_stops_seeing_but_a_door_stays_open(home, house):
    home.say(DRIVE, "on")
    home.say(DOOR, "on")
    house.new()
    home.say(DRIVE, "unavailable")
    home.say(DOOR, "unavailable")
    await home.wait(30)
    assert house.new() == [Seen("drive", house.drive, False)]
    home.say(DRIVE, "on")  # Back, still on: not news until it has been off.
    home.say(DOOR, "off")
    assert house.new() == [Opened("back", house.door, False)]
    home.say(DRIVE, "off")
    home.say(DRIVE, "on")
    assert house.new() == [Seen("drive", house.drive, True)]


async def test_faults_after_3_minutes_once(home, house):
    house.new()
    home.say(DRIVE, "unavailable")
    await home.wait(170)
    assert house.new() == []
    await home.wait(20)
    assert house.new() == [Device(house.drive, "drive", "Drive sensor", False)]
    await home.wait(600)
    assert house.new() == []
    home.say(DRIVE, "off")
    assert house.new() == [Device(house.drive, "drive", "Drive sensor", True)]


async def test_flapping_is_never_a_fault(home, house):
    house.new()
    for _ in range(10):
        home.say(DRIVE, "unavailable")
        await home.wait(60)
        home.say(DRIVE, "off")
        await home.wait(5)
    assert house.new() == []


async def test_part_of_a_camera_failing_leaves_the_rest(home, begin):
    person = home.add("binary_sensor.hall_person", device="Hall camera")
    moving = home.add("binary_sensor.hall_moving", device="Hall camera")
    camera = home.add("camera.hall", "idle", device="Hall camera")
    watching = begin(
        areas=[area("inside", "Hall", people=[person], movement=[moving], cameras=[camera])]
    )
    watching.new()
    home.say("camera.hall", "unavailable")
    await home.wait(200)
    assert watching.new() == [Device(camera["id"], "hall", "Hall", False)]
    home.say("binary_sensor.hall_moving", "on")
    assert len(watching.new()) == 1
    home.say("camera.hall", "idle")
    assert watching.new() == [Device(camera["id"], "hall", "Hall", True)]


async def test_a_whole_camera_failing_is_one_fault(home, begin):
    person = home.add("binary_sensor.hall_person", device="Hall camera")
    camera = home.add("camera.hall", "idle", device="Hall camera")
    watching = begin(areas=[area("inside", "Hall", people=[person], cameras=[camera])])
    watching.new()
    home.say("camera.hall", "unavailable")
    home.say("binary_sensor.hall_person", "unavailable")
    await home.wait(200)
    assert [(fault.name, fault.ok) for fault in watching.new()] == [("Hall camera", False)]


async def test_never_reported_is_a_problem_but_not_a_fault(home, begin):
    watching = begin(upstairs=[home.add("binary_sensor.landing", "unknown")])
    await home.wait(200)
    assert watching.new() == []
    assert [problem["text"] for problem in watching.watch.problems] == [
        "Landing hasn’t reported anything yet."
    ]
    home.say("binary_sensor.landing", "off")
    await home.wait(10)
    assert watching.watch.problems == []


# ----- Renamed, turned off, deleted -----


async def test_rename(home, house):
    house.new()
    await home.rename(DRIVE, "binary_sensor.front")
    assert house.new() == []
    home.say(DRIVE, "on")  # The old name means nothing now.
    assert house.new() == []
    home.say("binary_sensor.front", "on")
    assert house.new() == [Seen("drive", house.drive, True)]
    await home.rename("binary_sensor.front", "binary_sensor.gate")  # While on.
    await home.wait(200)
    assert house.new() == []
    home.say("binary_sensor.gate", "off")
    assert house.new() == [Seen("drive", house.drive, False)]


async def test_two_entities_swapping_names(home, house):
    house.new()
    await home.rename(DRIVE, "binary_sensor.spare")
    await home.rename(DOOR, DRIVE)
    await home.rename("binary_sensor.spare", DOOR)
    home.say(DRIVE, "on")
    assert house.new() == [Opened("back", house.door, True)]


@pytest.mark.parametrize("how", ["delete", "disable"])
async def test_gone_is_a_fault_and_coming_back_ends_it(hass, home, house, how):
    house.new()
    registry = er.async_get(hass)
    if how == "delete":
        registry.async_remove(DRIVE)
    else:
        registry.async_update_entity(DRIVE, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove(DRIVE)
    await home.wait(200)
    assert [(event.name, event.ok) for event in house.new()] == [("Drive sensor", False)]
    if how == "disable":
        registry.async_update_entity(DRIVE, disabled_by=None)
        home.say(DRIVE, "off")
    else:
        home.add(DRIVE, device="Drive sensor")
    assert [(event.name, event.ok) for event in house.new()] == [("Drive sensor", True)]
    home.say(DRIVE, "on")
    assert house.new() == [Seen("drive", house.drive, True)]


async def test_an_entity_outside_the_registry(home, begin):
    home.say("binary_sensor.yaml", "off")
    watching = begin(upstairs=[{"id": None, "entity_id": "binary_sensor.yaml"}])
    watching.new()
    home.say("binary_sensor.yaml", "on")
    assert watching.new() == [Upstairs(True, "binary_sensor.yaml")]


# ----- Restarts -----


async def test_a_door_in_the_first_minute_after_a_start_is_ignored(hass, home, begin):
    hass.set_state(CoreState.starting)
    drive = home.add(DRIVE, "unavailable")
    door = home.add(DOOR, "unavailable")
    watching = begin(
        areas=[area("front", "Drive", movement=[drive]), area("way_in", "Back", opens=[door])]
    )
    home.say(DRIVE, "off")
    home.say(DRIVE, "on")
    await home.wait(300)  # A slow start.
    assert watching.new() == []
    await restart(home)
    home.say(DRIVE, "off")
    home.say(DOOR, "off")
    home.say(DOOR, "on")
    await home.wait(45)
    home.say(DRIVE, "on")
    assert watching.new() == []
    await home.wait(30)
    # Somebody came to the drive and is still there. The door doesn't count as having opened.
    events = watching.new()
    assert {type(event) for event in events} == {Device, Seen}
    assert [each for each in events if isinstance(each, Seen)] == [
        Seen("drive", drive["id"], True, False)
    ]
    home.say(DOOR, "off")
    home.say(DOOR, "on")
    assert watching.new()[-1] == Opened("back", door["id"], True)


@pytest.mark.parametrize("what", ["inside", "on already", "gone again", "stopped answering"])
async def test_what_never_counts_after_a_start(hass, home, begin, what):
    hass.set_state(CoreState.starting)
    sensor = home.add(DRIVE, "on" if what == "on already" else "off")
    kind = "inside" if what == "inside" else "front"
    watching = begin(areas=[area(kind, "Drive", people=[sensor])])
    await restart(home)
    await home.wait(20)
    if what != "on already":
        home.say(DRIVE, "on")
    await home.wait(20)
    if what == "gone again":
        home.say(DRIVE, "off")
    if what == "stopped answering":
        home.say(DRIVE, "unavailable")
    await home.wait(40)
    assert not [each for each in watching.new() if isinstance(each, Seen)]
    home.say(DRIVE, "off")
    home.say(DRIVE, "on")  # The next time does.
    assert (watching.new()[-1].on, watching.watch.sees("drive")) == (True, True)


async def test_a_door_open_over_a_restart_is_offered_when_turning_on(home, begin):
    door = home.add(DOOR, "on")
    watching = begin(areas=[area("way_in", "Back", opens=[door])])
    assert not any(isinstance(event, Opened) for event in watching.new())
    assert watching.watch.open_unseen() == [Opened("back", door["id"], True)]
    assert watching.watch.open_unseen() == []
    home.say(DOOR, "off")
    assert watching.new() == [Opened("back", door["id"], False)]


async def test_a_door_that_closed_over_a_restart_is_said(hass, home, begin):
    hass.set_state(CoreState.starting)
    door = home.add(DOOR, "off")
    watching = begin(areas=[area("way_in", "Back", opens=[door])])
    await restart(home)
    await home.wait(75)
    assert Opened("back", door["id"], False) in watching.new()


async def test_faults_wait_10_minutes_after_a_start(hass, home, begin):
    hass.set_state(CoreState.starting)
    drive = home.add(DRIVE, "unavailable")
    watching = begin(areas=[area("front", "Drive", movement=[drive])])
    await restart(home)
    await home.wait(590)
    assert watching.new() == []
    await home.wait(20)
    assert watching.new() == [Device(drive["id"], "drive", "Drive", False)]


async def test_stop(home, house):
    house.new()
    house.watch.stop()
    home.say(DRIVE, "on")
    await home.wait(300)
    assert house.new() == []
