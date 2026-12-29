"""Who is home, from people and trackers, and whether each car is."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .engine.types import CarHome, Kind
from .settings import (
    OLD_LOCATION,
    Links,
    Place,
    Settings,
    Startup,
    links,
    read_place,
    ref_key,
    ref_name,
)

_OUT = 300  # How long out before it counts.
_CHECK = timedelta(seconds=15)
# A parked car stays where it is and often says nothing until it's driven again.
_OLD_CAR = 24 * 3600


@dataclass(slots=True)
class _Someone:
    """A person, or the car in a car area."""

    id: str
    name: str
    keys: list[str]
    oldest: int
    car: bool = False
    home: bool | None = None
    away_since: float | None = None  # Kept through dropouts and old locations.
    told: list[bool | None] = field(default_factory=list)  # The last CarHome, if any.


class Presence:
    """Follows people and cars.

    arrived(name)       someone, or their car, has just come home
    everyone_out(bool)  True once everyone has been out for 5 minutes, False when someone is home
    car_home(CarHome)   once at the start for each car area, then on every change
    changed()           who is home or what is wrong may have changed
    """

    def __init__(
        self,
        hass: HomeAssistant,
        settings: Settings,
        *,
        arrived: Callable[[str], None],
        everyone_out: Callable[[bool], None],
        car_home: Callable[[CarHome], None],
        changed: Callable[[], None] = lambda: None,
    ) -> None:
        """Prepare."""
        self._hass = hass
        self._arrived = arrived
        self._everyone_out = everyone_out
        self._car_home = car_home
        self._changed = changed
        people = [
            _Someone(
                person["id"],
                person["name"],
                [ref_key(ref) for ref in person["refs"]],
                OLD_LOCATION,
            )
            for person in settings["people"]
        ]
        cars = [
            _Someone(
                area["id"], area["name"], [ref_key(ref) for ref in area["location"]], _OLD_CAR, True
            )
            for area in settings["areas"]
            if area["kind"] == Kind.CAR
        ]
        self._everyone = [*people, *cars]
        self._links = Links(
            hass,
            [link.ref for link in links(settings) if link.use in ("person", "location")],
            self._said,
        )
        self._startup = Startup(hass)
        self._last: dict[str, bool | None] = {}
        self._silent: dict[str, float] = {}
        self._stops: list[CALLBACK_TYPE] = []
        self._all_out_since: float | None = None
        self.is_everyone_out = False
        self.problems: list[dict[str, Any]] = []

    @callback
    def start(self) -> None:
        """Begin following."""
        self._startup.start()
        self._links.start()
        now = dt_util.utcnow().timestamp()
        for someone in self._everyone:
            for key in someone.keys:
                self._last[key] = read_place(self._hass, self._links.state(key)).home
        self._work_out(now)
        self._stops.append(async_track_time_interval(self._hass, self._check, _CHECK))

    @callback
    def stop(self) -> None:
        """Stop following."""
        while self._stops:
            self._stops.pop()()
        self._links.stop()
        self._startup.stop()

    def people(self) -> list[dict[str, Any]]:
        """Each person, with home as True, False or None when it can't be told."""
        return [
            {"id": someone.id, "name": someone.name, "home": someone.home}
            for someone in self._everyone
            if not someone.car
        ]

    @callback
    def _check(self, _now: datetime) -> None:
        self._work_out(dt_util.utcnow().timestamp())

    @callback
    def _said(self, key: str, state: State | None) -> None:
        now = dt_util.utcnow().timestamp()
        before = self._last.get(key)
        home = read_place(self._hass, state).home
        self._last[key] = home
        came = [
            someone
            for someone in self._everyone
            if key in someone.keys
            # Only a real change from away to home, never a tracker that was silent.
            and before is False
            and home is True
            and someone.away_since is not None
            and now - someone.away_since >= _OUT
        ]
        self._work_out(now)
        for someone in came:
            self._arrived(someone.name)

    def _place(self, someone: _Someone, key: str, now: float) -> bool | None:
        """What a tracker says, or None when it can't be believed."""
        place: Place = read_place(self._hass, self._links.state(key))
        if place.home is not False or place.seen is None:
            return place.home  # An old "home" still means home.
        if now - place.seen > someone.oldest:
            return None
        # A start brings back where a phone was last. Only a new report says it's still there.
        started = self._startup.at
        if not place.own_time and (started is None or 0 < started and place.seen < started):
            return None
        return False

    @callback
    def _work_out(self, now: float) -> None:
        before = [someone.home for someone in self._everyone], self.is_everyone_out, self.problems
        for someone in self._everyone:
            said = [self._place(someone, key, now) for key in someone.keys]
            if True in said:
                someone.home = True
                someone.away_since = None
                continue
            someone.home = False if said and None not in said else None
            if someone.away_since is None and False in map(self._last.get, someone.keys):
                someone.away_since = now
        self._find_problems(now)
        for car in self._everyone:
            if car.car and car.told != [car.home]:
                car.told = [car.home]
                self._car_home(CarHome(car.id, car.home))
        self._work_out_everyone(now)
        after = [someone.home for someone in self._everyone], self.is_everyone_out, self.problems
        if after != before:
            self._changed()

    @callback
    def _work_out_everyone(self, now: float) -> None:
        homes = [someone.home for someone in self._everyone if not someone.car]
        if not homes or any(home is not False for home in homes):
            self._all_out_since = None
            # Not knowing for a while doesn't mean anyone came back.
            if self.is_everyone_out and True in homes:
                self.is_everyone_out = False
                self._everyone_out(False)
            return
        if self._all_out_since is None:
            self._all_out_since = now
        if not self.is_everyone_out and now - self._all_out_since >= _OUT:
            self.is_everyone_out = True
            self._everyone_out(True)

    def _find_problems(self, now: float) -> None:
        problems = []
        for key in dict.fromkeys(key for someone in self._everyone for key in someone.keys):
            if self._last.get(key) is not None:
                self._silent.pop(key, None)
                continue
            since = self._silent.setdefault(key, now)
            if self._startup.failed(since, now):
                name = ref_name(self._hass, self._links.ref(key))
                who = [someone.name for someone in self._everyone if key in someone.keys]
                text = f"{name} isn’t answering, so Lookout may not know where {who[0]} is."
                problems.append({"id": f"where-{key}", "text": text, "since": since})
        self.problems = problems
