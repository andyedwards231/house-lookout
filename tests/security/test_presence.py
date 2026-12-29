"""Who is home."""
# ruff: noqa: F401, F811 - fixtures are imported by name

from datetime import timedelta

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.house_lookout.engine.types import CarHome
from custom_components.house_lookout.presence import Presence
from tests.security.conftest_c import area, home, mock_bluetooth_adapters, settings

PHONE = "device_tracker.sam_phone"
ROUTER = "device_tracker.sam_wifi"
ALEX = "person.alex"


class Knowing:
    """A Presence and what it called back with."""

    def __init__(self, home, people=(), areas=()):
        self.heard = []
        self.presence = Presence(
            home.hass,
            settings(
                people=[{"id": name.lower(), "name": name, "refs": refs} for name, refs in people],
                areas=list(areas),
            ),
            arrived=lambda who: self.heard.append(f"arrived {who}"),
            everyone_out=lambda out: self.heard.append(f"out {out}"),
            car_home=self.heard.append,
        )
        self.presence.start()

    def new(self):
        heard, self.heard[:] = list(self.heard), []
        return heard

    def home(self, name="Sam"):
        return next(who["home"] for who in self.presence.people() if who["name"] == name)


@pytest.fixture
def begin(home):
    started = []

    def begin(*args, **more):
        started.append(Knowing(home, *args, **more))
        return started[-1]

    yield begin
    for knowing in started:
        knowing.presence.stop()


def gps(home, state, ago=0, entity_id=PHONE):
    """A Life360 kind of tracker: a place's name, and when it was last seen."""
    seen = dt_util.utcnow() - timedelta(seconds=ago)
    home.say(entity_id, state, source_type="gps", last_seen=seen.isoformat())


async def test_out_after_5_minutes_then_home(home, begin):
    knowing = begin([("Sam", [home.add(PHONE, "home", source_type="gps")])])
    gps(home, "Work")
    assert knowing.home() is False
    await home.wait(285)
    assert knowing.new() == []
    await home.wait(30)
    assert knowing.new() == ["out True"]
    gps(home, "home")
    assert knowing.new() == ["out False", "arrived Sam"]
    assert knowing.home() is True


async def test_a_short_trip_is_not_an_arrival(home, begin):
    knowing = begin([("Sam", [home.add(PHONE, "home", source_type="gps")])])
    gps(home, "not_home")
    await home.wait(200)
    gps(home, "home")
    assert knowing.new() == []


async def test_moving_between_places_away_is_still_out(home, begin):
    knowing = begin([("Sam", [home.add(PHONE, "home", source_type="gps")])])
    for place in ("not_home", "Work", "Gym"):
        gps(home, place)
        await home.wait(120)
    assert knowing.new() == ["out True"]


async def test_everyone_means_everyone(home, begin):
    sam, alex = home.add(PHONE, "Work", source_type="gps"), home.add(ALEX, "home")
    knowing = begin([("Sam", [sam]), ("Alex", [alex])])
    await home.wait(400)
    assert knowing.new() == []
    home.say(ALEX, "not_home")
    await home.wait(315)
    assert knowing.new() == ["out True"]
    home.say(ALEX, "home")
    assert knowing.new() == ["out False", "arrived Alex"]


async def test_nobody_or_no_tracker_is_never_out(home, begin):
    empty = begin()
    knowing = begin([("Sam", [home.add(PHONE, "Work", source_type="gps")]), ("Alex", [])])
    await home.wait(600)
    assert empty.new() == knowing.new() == []
    assert knowing.home("Alex") is None


async def test_two_trackers_disagreeing_means_home(home, begin):
    phone = home.add(PHONE, "Work", source_type="gps")
    router = home.add(ROUTER, "home", source_type="router")
    knowing = begin([("Sam", [phone, router])])
    assert knowing.home() is True
    await home.wait(400)
    assert knowing.new() == []
    home.say(ROUTER, "not_home", source_type="router")
    assert knowing.home() is False
    await home.wait(315)
    assert knowing.new() == ["out True"]
    home.say(ROUTER, "home", source_type="router")
    gps(home, "home")  # The second tracker catching up isn't another arrival.
    assert knowing.new() == ["out False", "arrived Sam"]


async def test_an_old_away_is_not_believed_but_coming_home_still_counts(home, begin):
    phone = home.add(PHONE, None)
    gps(home, "Work", ago=3 * 3600)
    knowing = begin([("Sam", [phone])])
    assert knowing.home() is None
    await home.wait(600)
    assert knowing.new() == []
    gps(home, "home")
    assert knowing.new() == ["arrived Sam"]


async def test_away_grows_old_without_calling_anyone_back(home, begin):
    phone = home.add(PHONE, None)
    gps(home, "Work")
    knowing = begin([("Sam", [phone])])
    await home.wait(330)
    assert knowing.new() == ["out True"]
    await home.wait(2 * 3600)
    assert knowing.home() is None and knowing.presence.is_everyone_out
    gps(home, "Work")
    await home.wait(330)
    assert knowing.new() == []


async def test_an_old_home_still_means_home(home, begin):
    phone = home.add(PHONE, None)
    gps(home, "home", ago=9 * 3600)
    assert begin([("Sam", [phone])]).home() is True


async def test_a_router_never_grows_old(home, begin):
    knowing = begin([("Sam", [home.add(ROUTER, "not_home", source_type="router")])])
    await home.wait(3 * 3600)
    assert knowing.home() is False


async def test_dropouts_are_neither_leaving_nor_arriving(home, begin):
    knowing = begin([("Sam", [home.add(ROUTER, "home", source_type="router")])])
    for silent in ("unavailable", "unknown"):
        home.say(ROUTER, silent)
        assert knowing.home() is None
        await home.wait(600)
        home.say(ROUTER, "home", source_type="router")
    assert knowing.new() == []
    home.say(ROUTER, "not_home", source_type="router")
    await home.wait(200)
    home.say(ROUTER, "unavailable")
    await home.wait(600)
    home.say(ROUTER, "home", source_type="router")
    assert knowing.new() == []


async def test_one_silent_tracker_means_not_known(home, begin):
    phone = home.add(PHONE, "Work", source_type="gps")
    knowing = begin([("Sam", [phone, home.add(ROUTER, "unavailable")])])
    await home.wait(400)
    assert knowing.home() is None and knowing.new() == []
    assert [problem["text"] for problem in knowing.presence.problems] == [
        "Sam wifi isn’t answering, so Lookout may not know where Sam is."
    ]
    home.say(ROUTER, "not_home", source_type="router")
    assert knowing.presence.problems == []


async def test_after_a_restart_an_away_must_be_said_again(hass, home, begin):
    hass.set_state(CoreState.starting)
    sam = home.add(PHONE, "Work", source_type="gps")  # What the phone app said last time.
    knowing = begin([("Sam", [sam])])
    await home.wait(30)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await home.wait(600)
    assert knowing.home() is None and knowing.new() == []
    home.say(PHONE, "Shop", source_type="gps")
    assert knowing.home() is False
    await home.wait(330)
    assert knowing.new() == ["out True"]


async def test_home_soon_after_a_restart_is_not_an_arrival(hass, home, begin):
    hass.set_state(CoreState.starting)
    knowing = begin([("Sam", [home.add(PHONE, "not_home", source_type="gps")])])
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await home.wait(60)
    gps(home, "home")
    assert knowing.new() == []


async def test_rename_and_delete(hass, home, begin):
    knowing = begin([("Sam", [home.add(ROUTER, "home", source_type="router")])])
    await home.rename(ROUTER, "device_tracker.new_name")
    assert knowing.home() is True and knowing.new() == []
    home.say("device_tracker.new_name", "not_home", source_type="router")
    assert knowing.home() is False
    er.async_get(hass).async_remove("device_tracker.new_name")
    hass.states.async_remove("device_tracker.new_name")
    await home.wait(400)
    assert knowing.home() is None and knowing.new() == []
    assert len(knowing.presence.problems) == 1


async def test_car(home, begin):
    tracker = home.add("device_tracker.car", "home", source_type="gps")
    knowing = begin(
        areas=[area("car", "Car", location=[tracker]), area("car", "Van"), area("front", "Drive")]
    )
    assert knowing.new() == [CarHome("car", True), CarHome("van", None)]
    gps(home, "not_home", entity_id="device_tracker.car")
    assert knowing.new() == [CarHome("car", False)]
    await home.wait(4 * 3600)  # Parked at work all day.
    assert knowing.new() == []
    home.say("device_tracker.car", "unavailable")
    assert knowing.new() == [CarHome("car", None)]
    gps(home, "not_home", entity_id="device_tracker.car")
    gps(home, "home", entity_id="device_tracker.car")
    assert knowing.new() == [CarHome("car", False), CarHome("car", True), "arrived Car"]
    assert knowing.presence.people() == []


async def test_stop(home, begin):
    knowing = begin([("Sam", [home.add(ROUTER, "home", source_type="router")])])
    knowing.presence.stop()
    home.say(ROUTER, "not_home", source_type="router")
    await home.wait(600)
    assert knowing.new() == []
