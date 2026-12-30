"""Turns what chosen devices say into events for the rules.

In events, `device` is the physical device for Seen, so a camera's movement and person
sensors count as one. For Opened it is too, unless the device has several doors: then each
is told apart by its own sensor. None of these change with a rename.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, State, callback
from homeassistant.core import Event as BusEvent
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .engine.types import Device, Event, LightsChanged, Opened, Seen, Upstairs
from .settings import (
    Links,
    Settings,
    Startup,
    answering,
    device_key,
    links,
    on_a_camera,
    ref_key,
    ref_name,
)

_CHECK = timedelta(seconds=5)
_LOST = 20  # A sensor that goes silent for longer isn't seeing anyone any more.
_RETURNING = 60  # The parts of a device come back one by one.
_ORDERED = 10  # Home Assistant says who changed an entity for 5 seconds after they did.
_SEES = ("people", "movement", "upstairs")
_GUARDS = (*_SEES, "opens", "cameras", "sirens")  # Whose silence people must hear about.


def read_sensor(state: State) -> bool | None:
    """Whether it sees someone or is open. None in between, such as a lock turning."""
    if state.domain == "lock":
        return {"unlocked": True, "open": True, "opening": True, "locked": False}.get(state.state)
    if state.domain == "cover":
        return state.state != "closed"
    return {"on": True, "off": False}.get(state.state)


@dataclass(slots=True)
class _Sensor:
    """One chosen entity, wherever it's used."""

    key: str
    device: str
    area: str | None  # The first one it is in, for a fault.
    opens: list[str] = field(default_factory=list)
    door: str = ""  # What Opened calls it.
    on: bool = False  # As far as the rules have been told.
    unseen: bool = False  # On since a time nobody saw. Counts only after its next off.
    outside: bool = True  # Sees people outside, and does nothing else.
    late: bool = False  # Came on just after a restart, having been off.
    lost: bool = False  # Silent too long to go on counting what it last saw.
    silent_since: float | None = None


@dataclass(slots=True)
class _Seer:
    """One device in one area, or upstairs when area is None."""

    area: str | None
    device: str
    sensors: dict[str, bool] = field(default_factory=dict)  # Key, and whether it means a person.
    on: bool = False
    person: bool = False


class RoomLights:
    """Tells the rules when Home Assistant itself switches a light a camera can see.

    A light changed by an automation, an app or a voice has the context of the service call
    that changed it. One changed at the wall has a context nobody has seen before, and isn't
    told, because someone is standing there.
    """

    def __init__(
        self, hass: HomeAssistant, settings: Settings, tell: Callable[[Event], None]
    ) -> None:
        """Prepare."""
        self._hass = hass
        self._tell = tell
        self._areas: dict[str, list[str]] = {}
        chosen = [link for link in links(settings) if link.use == "room_lights"]
        for _, area, ref in chosen:
            self._areas.setdefault(ref_key(ref), []).append(area["id"])
        self._links = Links(hass, [link.ref for link in chosen], self._said)
        self._was: dict[str, tuple[str, Any]] = {}
        self._orders: dict[str, float] = {}  # The contexts of recent service calls.
        self._stop: CALLBACK_TYPE | None = None

    @callback
    def start(self) -> None:
        """Begin following, if any were chosen."""
        if not self._areas:
            return
        self._links.start()
        for key in self._areas:
            state = self._links.state(key)
            if answering(state):
                self._was[key] = self._look(state)
        self._stop = self._hass.bus.async_listen(EVENT_CALL_SERVICE, self._called)

    @callback
    def stop(self) -> None:
        """Stop following."""
        self._links.stop()
        if self._stop:
            self._stop()
            self._stop = None

    @staticmethod
    def _look(state: State) -> tuple[str, Any]:
        return state.state, state.attributes.get("brightness")

    @callback
    def _called(self, event: BusEvent) -> None:
        now = dt_util.utcnow().timestamp()
        self._orders.pop(event.context.id, None)  # So the oldest is always first.
        self._orders[event.context.id] = now
        while now - next(iter(self._orders.values())) > _ORDERED:
            del self._orders[next(iter(self._orders))]

    @callback
    def _said(self, key: str, state: State | None) -> None:
        if not answering(state):
            return
        before, self._was[key] = self._was.get(key), self._look(state)
        if before in (None, self._was[key]):
            return
        at = self._orders.get(state.context.id)
        if at is None or dt_util.utcnow().timestamp() - at > _ORDERED:
            return
        for area in self._areas[key]:
            self._tell(LightsChanged(area))


class Watch:
    """Follows every chosen device and calls back with one event at a time."""

    def __init__(
        self, hass: HomeAssistant, settings: Settings, tell: Callable[[Event], None]
    ) -> None:
        """Prepare."""
        self._hass = hass
        self._tell = tell
        self._sensors: dict[str, _Sensor] = {}
        self._seers: dict[tuple[str | None, str], _Seer] = {}
        chosen = [link for link in links(settings) if link.use in _GUARDS]
        for use, area, ref in chosen:
            key, area_id = ref_key(ref), area["id"] if area else None
            sensor = self._sensors.get(key)
            if sensor is None:
                sensor = _Sensor(key, device_key(hass, ref), area_id)
                self._sensors[key] = sensor
            if use not in _SEES or area is None or area["kind"] == "inside":
                sensor.outside = False
            if use == "opens":
                sensor.opens.append(area_id)
            elif use in _SEES:
                seer = self._seers.setdefault(
                    (area_id, sensor.device), _Seer(area_id, sensor.device)
                )
                seer.sensors[key] = seer.sensors.get(key, False) or use == "people"
        doors = [sensor for sensor in self._sensors.values() if sensor.opens]
        for sensor in doors:
            alone = [door.device for door in doors].count(sensor.device) == 1
            sensor.door = sensor.device if alone else sensor.key
        self._links = Links(hass, [link.ref for link in chosen], self._said)
        self._room_lights = RoomLights(hass, settings, tell)
        self._startup = Startup(hass)
        self._ready = False
        self._ok: dict[str, bool] = {}
        self._back: dict[str, float] = {}  # When a device began to answer again.
        self._stops: list[CALLBACK_TYPE] = []
        # Devices that answer but have said nothing yet. Too ordinary for an alert.
        self.problems: list[dict[str, Any]] = []

    @callback
    def start(self) -> None:
        """Begin following. Events can come before this returns."""
        now = dt_util.utcnow().timestamp()
        self._startup.start()
        self._room_lights.start()
        self._links.start()
        for sensor in self._sensors.values():
            sensor.silent_since = now  # So whatever is on already isn't news.
            self._read(sensor, self._links.state(sensor.key), now)
        self._stops.append(async_track_time_interval(self._hass, self._check, _CHECK))
        self._check()

    @callback
    def stop(self) -> None:
        """Stop following."""
        while self._stops:
            self._stops.pop()()
        self._links.stop()
        self._room_lights.stop()
        self._startup.stop()

    @property
    def devices(self) -> int:
        """How many devices are followed."""
        return len({sensor.device for sensor in self._sensors.values()})

    def known(self) -> set[str]:
        """Everything an event can call the devices that are followed."""
        return {
            name
            for sensor in self._sensors.values()
            for name in (sensor.key, sensor.device, sensor.door)
            if name
        }

    def doors(self) -> dict[str, set[str]]:
        """What Opened calls the doors of each area."""
        found: dict[str, set[str]] = {}
        for sensor in self._sensors.values():
            for area in sensor.opens:
                found.setdefault(area, set()).add(sensor.door)
        return found

    def sees(self, area: str) -> bool | None:
        """Whether a person is seen in an area now. False is only movement, None is nothing."""
        seen = [seer.person for seer in self._seers.values() if seer.area == area and seer.on]
        return True in seen if seen else None

    @callback
    def again(self) -> None:
        """Say once more who is seen now, because the rules forget it with new settings."""
        for seer in self._seers.values():
            if seer.on and seer.area is None:
                self._tell(Upstairs(True, seer.device))
            elif seer.on:
                self._tell(self._seen(seer))

    def name(self, device: str) -> str:
        """What people call a device from an event."""
        if device in self._sensors:
            return ref_name(self._hass, self._links.ref(device))
        keys = [sensor.key for sensor in self._sensors.values() if sensor.device == device]
        entry = dr.async_get(self._hass).async_get(device)
        if entry and (entry.name_by_user or entry.name):
            return entry.name_by_user or entry.name
        return ref_name(self._hass, self._links.ref(keys[0])) if keys else ""

    @callback
    def open_unseen(self) -> list[Opened]:
        """Doors that have been open since before anyone looked, such as over a restart.

        Pass these to the rules while Lookout is off, just before turning it on, so that
        they count as left open. They aren't sent as events, because a door that comes
        back open must never start a countdown.
        """
        found = []
        for sensor in self._sensors.values():
            state = self._links.state(sensor.key)
            if sensor.opens and sensor.unseen and answering(state) and read_sensor(state):
                sensor.on, sensor.unseen = True, False
                found += [Opened(area, sensor.door, True) for area in sensor.opens]
        return found

    # ----- What devices say -----

    @callback
    def _said(self, key: str, state: State | None) -> None:
        now = dt_util.utcnow().timestamp()
        sensor = self._sensors[key]
        self._read(sensor, state, now)
        if self._ready:
            self._check_faults(now, sensor.device)

    @callback
    def _read(self, sensor: _Sensor, state: State | None, now: float) -> None:
        if not answering(state):
            if sensor.silent_since is None:
                sensor.silent_since = now
            return
        silent, sensor.silent_since = sensor.silent_since is not None, None
        on = read_sensor(state)
        if on is None:
            sensor.unseen |= silent and not sensor.on
            return
        if on and not sensor.on:
            if silent:
                sensor.unseen = True
            elif self._startup.settling(now) and not sensor.unseen:
                sensor.unseen = sensor.late = True
            if sensor.unseen:
                return
        if not on:
            if sensor.unseen and not sensor.on:
                # The rules may remember it as open, and would miss the next time it opens.
                for area in sensor.opens:
                    self._tell(Opened(area, sensor.door, False))
            sensor.unseen = sensor.late = sensor.lost = False
        if on != sensor.on:
            sensor.on = on
            for area in sensor.opens:
                self._tell(Opened(area, sensor.door, on))
        self._see(sensor)

    @callback
    def _see(self, sensor: _Sensor) -> None:
        """Work out what the device sees in each area it is in."""
        for seer in self._seers.values():
            if sensor.key not in seer.sensors:
                continue
            seeing = [
                person
                for key, person in seer.sensors.items()
                if self._sensors[key].on and not self._sensors[key].lost
            ]
            on = bool(seeing)
            # Once it was a person, it stays one until nothing is seen.
            person = on and (seer.person or True in seeing)
            if (on, person) == (seer.on, seer.person):
                continue
            seer.on, seer.person = on, person
            if seer.area is None:
                self._tell(Upstairs(on, seer.device))
            else:
                self._tell(self._seen(seer))

    def _seen(self, seer: _Seer) -> Seen:
        picture = seer.on and not seer.person and on_a_camera(self._hass, seer.device)
        return Seen(seer.area, seer.device, seer.on, seer.person, picture)

    # ----- Silence -----

    @callback
    def _check(self, _now: datetime | None = None) -> None:
        now = dt_util.utcnow().timestamp()
        for sensor in self._sensors.values():
            silent = sensor.silent_since
            if sensor.on and not sensor.lost and silent is not None and now - silent > _LOST:
                sensor.lost = True
                self._see(sensor)
        if self._startup.settling(now):
            return
        if not self._ready:
            self._ready = True
            # The rules may remember a door that was open before a restart.
            for sensor in self._sensors.values():
                if not sensor.on and not sensor.unseen and sensor.silent_since is None:
                    for area in sensor.opens:
                        self._tell(Opened(area, sensor.door, False))
                # Someone may have come during that time, and stayed. Outside that never means
                # sirens. Inside it could, so there and for doors it waits for the next time.
                if sensor.late and sensor.outside and sensor.silent_since is None:
                    sensor.on, sensor.unseen, sensor.late = True, False, False
                    self._see(sensor)
        self._check_faults(now)

    @callback
    def _check_faults(self, now: float, only: str | None = None) -> None:
        devices: dict[str, list[_Sensor]] = {}
        for sensor in self._sensors.values():
            if only in (None, sensor.device):
                devices.setdefault(sensor.device, []).append(sensor)
        for device, sensors in devices.items():
            silent = [sensor for sensor in sensors if sensor.silent_since is not None]
            failed = [sensor for sensor in silent if self._failed(sensor, now)]
            for sensor in failed:
                if sensor.on:  # The rules forget it now, so if it's on later nobody saw it.
                    sensor.on, sensor.unseen = False, True
            if len(failed) == len(sensors):
                self._tell_ok(device, sensors[0], False)
                continue
            if len(silent) < len(sensors):
                if self._ok.get(device) is False:
                    self._back[device] = now
                self._tell_ok(device, sensors[0], True)
            if now - self._back.get(device, 0) < _RETURNING:
                continue
            if len(sensors) == 1:
                continue
            # Part of a device failed. The rest of it still counts.
            for sensor in sensors:
                if sensor in failed:
                    self._tell_ok(sensor.key, sensor, False)
                elif sensor not in silent:
                    self._tell_ok(sensor.key, sensor, True)
        if only is None:
            self._find_problems(now)

    def _failed(self, sensor: _Sensor, now: float) -> bool:
        if not self._startup.failed(sensor.silent_since, now):
            return False
        state = self._links.state(sensor.key)
        return state is None or state.state == "unavailable"

    @callback
    def _tell_ok(self, device: str, sensor: _Sensor, ok: bool) -> None:
        # Good news is sent once at the start too, in case the rules remember a fault.
        if self._ok.get(device) != ok:
            self._ok[device] = ok
            self._tell(Device(device, sensor.area, self.name(device), ok))

    def _find_problems(self, now: float) -> None:
        self.problems = [
            {
                "id": f"silent-{sensor.key}",
                "text": f"{self.name(sensor.key)} hasn’t reported anything yet.",
                "since": sensor.silent_since,
            }
            for sensor in self._sensors.values()
            if (sensor.opens or any(sensor.key in seer.sensors for seer in self._seers.values()))
            and sensor.silent_since is not None
            and self._startup.failed(sensor.silent_since, now)
            and not self._failed(sensor, now)
        ]
