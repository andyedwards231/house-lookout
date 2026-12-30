"""Everything the rules remember. It's all plain values, so it can be saved as JSON."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

from .types import Level, Mode

# A moment in Unix seconds. Every field marked When moves if the clock is put back.
type When = float


@dataclass(slots=True)
class On:
    """A device that sees someone now."""

    person: bool = False
    counts: bool = True  # False when it was already on as the mode was turned on.
    at: When = 0.0
    # Perhaps only the lights, so it doesn't count yet. If it's still going then, it does.
    lights_until: When | None = None


@dataclass(slots=True)
class Track:
    """Someone in one outside area. Movement without a person counts at half speed."""

    started: When
    at: When  # When count was last worked out.
    count: float = 0.0
    off: When | None = None  # Since when nobody is seen.
    person_off: When | None = None  # Since when no person is seen, and the count then.
    person_count: float = 0.0
    person: bool = False  # A person was seen at some time, not only movement.
    fired: int = 0  # 0, then 1 after the first alert and 2 after the second.
    quiet: bool = False


@dataclass(slots=True)
class Inner:
    """A door or movement inside that nobody has explained yet."""

    incident: str
    level: Level
    area: str
    device: str
    started: When
    ends: When | None = None  # When this stage is over.
    seconds: int = 0
    door: bool = False
    arrived: bool = False  # Someone has just come home, so it never ends in sirens.
    trap: bool = False  # A door opened with no code: movement inside is a break-in.
    roused: bool = False  # Movement upstairs since the door opened.
    loose: bool = False  # The door had been opening by itself.
    one_sign: bool = False
    more: bool = False  # One more device since a resident got up. They may sound the sirens.
    seen: list[str] = field(default_factory=list)  # Inside devices that saw it.
    moved_area: str | None = None  # Where someone was last seen inside, and by what.
    moved_device: str | None = None
    areas: list[str] = field(default_factory=list)  # Worth pictures.
    shot: When | None = None  # The next picture.
    shots_left: int = 0
    stepped: bool = False


@dataclass(slots=True)
class Siren:
    started: When
    until: When


@dataclass(slots=True)
class Sign:
    at: When
    person: bool


@dataclass(slots=True)
class Out:
    """Someone in the house opened this door, and may be out."""

    at: When
    closed: When | None = None
    back: bool = False  # The door has opened again. Done once they're seen inside.


@dataclass(slots=True)
class Loose:
    """A door that opened by itself, as far as anyone can tell. It may do so all night."""

    at: When  # When it last opened.
    area: str
    told: When = 0.0  # When the alert about it went out.
    again: bool = False  # It has opened since then.
    stands: bool = False  # People know that it's standing open.


@dataclass(slots=True)
class State:
    now: When
    mode: Mode = Mode.OFF
    level: Level = Level.QUIET
    since: When = 0.0
    number: int = 0  # Of incidents so far.

    # What devices say, by area.
    seen: dict[str, dict[str, On]] = field(default_factory=dict)
    open: dict[str, list[str]] = field(default_factory=dict)
    recheck: list[str] = field(default_factory=list)  # Open before a restart. May have closed.
    changed: dict[str, When] = field(default_factory=dict)
    lights: dict[str, When] = field(default_factory=dict)  # When they were last switched.
    failed: dict[str, str | None] = field(default_factory=dict)
    failed_before: list[str] = field(default_factory=list)  # A restart: may be working again.
    car_away: list[str] = field(default_factory=list)

    # Outside.
    outside: str | None = None  # The incident all tracks share.
    tracks: dict[str, Track] = field(default_factory=dict)
    cars: dict[str, When] = field(default_factory=dict)  # When each car's alert went out.
    car_incidents: dict[str, str] = field(default_factory=dict)
    hold_until: When | None = None
    car_hold_until: When | None = None
    leaving_until: When | None = None
    out: dict[str, Out] = field(default_factory=dict)  # By door device.
    loose: dict[str, Loose] = field(default_factory=dict)  # The same.

    # Inside.
    inside: str = "off"
    inside_since: When = 0.0
    watch_from: When | None = None  # Away: when inside starts being watched.
    pet_told: bool = False  # Since the mode was turned on.
    moved: When | None = None  # In an area watched now.
    moved_anywhere: When | None = None
    upstairs: list[str] = field(default_factory=list)
    upstairs_moved: When | None = None
    went_in: When = 0.0  # When movement last started inside, and upstairs. The later one says
    went_up: When = 0.0  # which way they were going.
    gone_up: bool = False  # Movement upstairs since Night was turned on.
    signs: dict[str, Sign] = field(default_factory=dict)
    one_sign_at: When | None = None
    arrived: When | None = None
    arrival_asked: bool = False  # That arrival has had its countdown.
    inner: Inner | None = None
    last_seen: When = 0.0

    sirens: dict[str, Siren] = field(default_factory=dict)  # By area. "" is the break-in's.
    showing: list[str] = field(default_factory=list)  # Incidents with a notification.
    log: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # Of incidents now.


def dump(state: State) -> dict[str, Any]:
    return asdict(state)


def load(data: dict[str, Any]) -> State:
    state = _make(State, data)
    state.mode = Mode(state.mode)
    state.level = Level(state.level)
    state.seen = {
        area: {device: _make(On, on) for device, on in devices.items()}
        for area, devices in state.seen.items()
    }
    state.tracks = {area: _make(Track, track) for area, track in state.tracks.items()}
    state.signs = {device: _make(Sign, sign) for device, sign in state.signs.items()}
    state.out = {device: _make(Out, out) for device, out in state.out.items()}
    state.loose = {device: _make(Loose, loose) for device, loose in state.loose.items()}
    state.sirens = {area: _make(Siren, siren) for area, siren in state.sirens.items()}
    if state.inner is not None:
        state.inner = _make(Inner, state.inner)
        state.inner.level = Level(state.inner.level)
    return state


def _make(cls, data: dict[str, Any]):
    known = {f.name for f in fields(cls)}
    return cls(**{key: value for key, value in data.items() if key in known})


def shift(state: State, by: float) -> None:
    """Move every moment, so a corrected clock doesn't stretch a countdown or a siren."""
    parts = [state, *state.tracks.values(), *state.signs.values(), *state.sirens.values()]
    parts += [*state.out.values(), *state.loose.values()]
    parts += [on for devices in state.seen.values() for on in devices.values()]
    if state.inner is not None:
        parts.append(state.inner)
    for part in parts:
        for f in fields(part):
            value = getattr(part, f.name)
            if value is None or "When" not in f.type:
                continue
            if isinstance(value, dict):
                value = {key: moment + by for key, moment in value.items()}
            else:
                value += by
            setattr(part, f.name, value)
