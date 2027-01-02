"""The security settings: their shape, their file, and the links to entities in them.

A link is the same as in layout.py: a registry ID that survives a rename, and the
last known name for entities that are not in the registry.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from typing import Any, NamedTuple

import probatio as vol
from homeassistant.const import (
    ATTR_FRIENDLY_NAME,
    EVENT_HOMEASSISTANT_STARTED,
    STATE_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
    split_entity_id,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine.types import Area, Config, Kind, Mode
from .layout import _KEY, Ref, _bool, _many, _name, _ref, _text, _unique, find_entry, resolve_ref

_LOGGER = logging.getLogger(__name__)
_VERSION, _MINOR = 1, 1
_WRITE_DELAY = 10

type Settings = dict[str, Any]

STEPS = ("seen", "first", "second", "entry", "break_in", "over")
PRESETS = {"relaxed": (60, 240), "balanced": (30, 120), "strict": (15, 60)}
AREA_USES = ("people", "movement", "opens", "cameras", "lights", "room_lights", "location")
TABLET_USES = ("screen", "battery", "charger", "wake", "show")
# Which kinds of entity each choice may use.
SENSORS = ("binary_sensor",)
OPENS = ("binary_sensor", "lock", "cover")
LIGHTS = ("light", "switch")
SIRENS = ("siren", "switch", "media_player")
SPEAKERS = ("media_player", "assist_satellite", "notify")
PEOPLE = ("person", "device_tracker")
# What can bring a camera up on a wall tablet. A doorbell may be any of these.
SHOWS = ("binary_sensor", "event", "input_boolean")
FOLLOW = (
    "input_boolean",
    "binary_sensor",
    "schedule",
    "switch",
    "input_select",
    "select",
    "sensor",
)
_USABLE = (
    *OPENS,
    *LIGHTS,
    *SIRENS,
    *SPEAKERS,
    *PEOPLE,
    *FOLLOW,
    "camera",
    "event",
    "tts",
    "ai_task",
    "script",
)

OLD_LOCATION = 2 * 3600  # Older than this, a tracker's "away" can't be believed.
_VERY_OLD = 24 * 3600


class SettingsError(HomeAssistantError):
    """The settings can't be used, with a reason a person can read."""


class SettingsConflict(SettingsError):
    """Someone else saved the settings first."""


# ---------- Shape ----------


def _whole(low: int, high: int):
    def check(value: Any) -> int:
        whole = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
        if isinstance(value, bool) or not whole:
            raise vol.Invalid("must be a whole number")
        if not low <= value <= high:
            raise vol.Invalid(f"must be from {low} to {high}")
        return int(value)

    return check


def _one_of(*choices: Any):
    def check(value: Any) -> Any:
        if value not in choices:
            raise vol.Invalid(f"must be one of {', '.join(map(str, choices))}")
        return value

    return check


def _time(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise vol.Invalid("must be a time such as 22:30")
    return value


def _once(items: list) -> list:
    """Drop repeats and keep the order."""
    return [item for index, item in enumerate(items) if item not in items[:index]]


def _opt(key: str, default: Any):
    return vol.Optional(key, default=lambda: default() if callable(default) else default)


def _refs(domains: tuple[str, ...]):
    return _many(_ref(domains), 60, _once)


def _maybe(check: Any):
    return lambda value: None if value is None else check(value)


_ID = vol.All(str, vol.Length(1, 255))
_IDS = _many(_ID, 30, _once)
_VOLUME = _whole(0, 100)
_FIRST, _SECOND = _whole(15, 300), _whole(30, 600)
_SOUNDERS = _many(
    {
        vol.Required("id"): _KEY,
        vol.Required("ref"): _ref(SIRENS),
        _opt("volume", 80): _VOLUME,
        _opt("sound", None): _maybe(_text(1000)),
    },
    30,
    _unique("id"),
)


def _alerts() -> dict:
    return {
        _opt("phones", list): _IDS,
        _opt("speakers", list): _many(
            {vol.Required("ref"): _ref(SPEAKERS), _opt("volume", 40): _VOLUME}, 30
        ),
    }


_SHAPE = {
    _opt("areas", list): _many(
        {
            vol.Required("id"): _KEY,
            vol.Required("name"): _name,
            vol.Required("kind"): _one_of(*(str(kind) for kind in Kind)),
            _opt("when", "both"): _one_of("both", "night", "away"),
            _opt("people", list): _refs(SENSORS),
            _opt("movement", list): _refs(SENSORS),
            _opt("opens", list): _refs(OPENS),
            _opt("cameras", list): _refs(("camera",)),
            _opt("lights", list): _refs(LIGHTS),
            _opt("room_lights", list): _refs(LIGHTS),
            _opt("location", list): _refs(("device_tracker",)),
            _opt("times", None): vol.Any(
                None, {vol.Required("first"): _FIRST, vol.Required("second"): _SECOND}
            ),
            _opt("hand_siren", False): _bool,
            _opt("sirens", list): _SOUNDERS,
        },
        60,
        _unique("id"),
    ),
    _opt("sirens", list): _SOUNDERS,
    _opt("siren_minutes", 3): _whole(1, 10),
    _opt("night", dict): _alerts(),
    _opt("away", dict): _alerts(),
    _opt("backup", list): _IDS,
    _opt("voice", None): _maybe(_ref(("tts",))),
    _opt("people", list): _many(
        {
            vol.Required("id"): _KEY,
            vol.Required("name"): _name,
            _opt("refs", list): _refs(PEOPLE),
        },
        20,
        _unique("id"),
    ),
    _opt("night_on", dict): {
        _opt("how", "hand"): _one_of("hand", "time", "follow"),
        _opt("from", "22:30"): _time,
        _opt("to", "06:30"): _time,
        _opt("follow", None): _maybe(_ref(FOLLOW)),
        _opt("follow_state", "on"): _text(100),
    },
    _opt("away_on", "ask"): _one_of("ask", "auto", "hand"),
    _opt("upstairs", list): _refs(SENSORS),
    _opt("entry_seconds", 45): _whole(15, 120),
    _opt("preset", "balanced"): _one_of(*PRESETS, "own"),
    _opt("first", 30): _FIRST,
    _opt("second", 120): _SECOND,
    _opt("signs", 2): _whole(1, 2),
    _opt("movers", False): _bool,
    _opt("practice", dict): {
        _opt("on", True): _bool,
        _opt("days", 14): _whole(1, 60),
        _opt("until", None): _maybe(vol.Coerce(float)),
    },
    _opt("ai", dict): {
        _opt("on", False): _bool,
        _opt("ref", None): _maybe(_ref(("ai_task",))),
    },
    _opt("tablets", list): _many(
        {
            vol.Required("id"): _KEY,
            vol.Required("name"): _name,
            vol.Required("user_id"): _ID,
            _opt("screen", None): _maybe(_ref(LIGHTS)),
            _opt("wake", list): _refs(SENSORS),
            _opt("screen_off", 0): _one_of(0, 1, 2, 5, 10, 30),
            _opt("battery", None): _maybe(_ref(("sensor",))),
            _opt("warn", 20): _one_of(0, 10, 15, 20, 30),
            _opt("charger", None): _maybe(_ref(("switch",))),
            _opt("charge_from", 20): _whole(10, 80),
            _opt("charge_to", 85): _whole(30, 100),
        },
        20,
        _unique("id"),
    ),
    _opt("shows", list): _many(
        {
            vol.Required("id"): _KEY,
            _opt("name", ""): _text(60),
            vol.Required("when"): _ref(SHOWS),
            vol.Required("camera"): _ref(("camera",)),
            _opt("seconds", 30): _one_of(15, 30, 60, 120),
        },
        10,
        _unique("id"),
    ),
    _opt("tablet_return", 120): _one_of(0, 15, 30, 60, 120, 300, 600),
    _opt("tablet_night", dict): {
        _opt("how", "night"): _one_of("night", "time"),
        _opt("from", "22:30"): _time,
        _opt("to", "06:30"): _time,
    },
    _opt("hide_sidebar", False): _bool,
    _opt("car_reminder", True): _bool,
    _opt("history_days", 14): _whole(1, 60),
    _opt("wording", dict): {_KEY: _text(300)},
    _opt("scripts", dict): {vol.Optional(step): _maybe(_ref(("script",))) for step in STEPS},
    _opt("finished", False): _bool,
}
SCHEMA = vol.Schema(_SHAPE)
_UPGRADE = vol.Schema(_SHAPE, extra=vol.REMOVE_EXTRA)

_WORDS = {
    "people": "people",
    "movement": "movement",
    "opens": "doors and windows",
    "cameras": "cameras",
    "lights": "lights",
    "room_lights": "lights that can set off the camera",
    "location": "location",
    "times": "times",
    "first": "first alert",
    "second": "second alert",
    "sirens": "sirens",
    "night": "Night",
    "away": "Away",
    "phones": "phones",
    "speakers": "speakers",
    "volume": "volume",
    "siren_minutes": "siren time",
    "entry_seconds": "time to type the code",
    "night_on": "turning on at night",
    "follow": "what to follow",
    "upstairs": "upstairs",
    "practice": "practice",
    "tablets": "tablets",
    "shows": "cameras that come up",
    "tablet_return": "going back to the first page",
    "tablet_night": "tablets at night",
    "history_days": "days of history",
    "wording": "wording",
    "scripts": "scripts",
    "name": "name",
}


def _explain(err: vol.Invalid, value: Any) -> str:
    """Say what is wrong and where, in words from the page."""
    if isinstance(err, vol.MultipleInvalid):
        err = err.errors[0]
    where: list[str] = []
    for step in err.path:
        step = str(step) if isinstance(step, vol.Marker) else step
        try:
            value = value[step]
        except KeyError, IndexError, TypeError:
            value = None
        name = value.get("name") if isinstance(value, dict) else None
        if isinstance(name, str) and name.strip():
            where = [" ".join(name.split())[:60]]
        elif step in _WORDS:
            where.append(_WORDS[step])
    if isinstance(err, vol.RequiredFieldInvalid):
        reason = "something is missing"
    elif type(err) is vol.Invalid:
        reason = err.msg  # One of the sentences in this file or layout.py.
    else:
        reason = "this isn’t something Lookout can use"
    text = f"{', '.join(where)}: {reason}" if where else reason
    return text[:1].upper() + text[1:] + "."


def _checked(schema: vol.Schema, value: Any) -> Settings:
    try:
        settings = schema(value)
    except vol.Invalid as err:
        raise SettingsError(_explain(err, value)) from err
    if settings["preset"] in PRESETS:
        settings["first"], settings["second"] = PRESETS[settings["preset"]]
    for name, times in (
        ("Times", settings),
        *((area["name"], area["times"]) for area in settings["areas"] if area["times"]),
    ):
        if times["second"] <= times["first"]:
            raise SettingsError(f"{name}: the second alert must come after the first.")
    night = settings["night_on"]
    if night["how"] == "time" and night["from"] == night["to"]:
        raise SettingsError("Night can’t start and end at the same time.")
    tablets = settings["tablet_night"]
    if tablets["how"] == "time" and tablets["from"] == tablets["to"]:
        raise SettingsError("Tablets can’t start and stop showing Lookout at the same time.")
    for tablet in settings["tablets"]:
        if tablet["charger"] and tablet["charge_to"] - tablet["charge_from"] < 10:
            raise SettingsError(
                f"{tablet['name']}: charging must stop at least 10% above its start."
            )
    return settings


def check_settings(value: Any) -> Settings:
    """Return a clean copy of the settings, or say what is wrong with them."""
    return _checked(SCHEMA, value)


def upgrade_settings(value: Any) -> Settings:
    """Fill in what an older or partial file lacks, and drop what isn't used any more."""
    night = value.get("night_on") if isinstance(value, dict) else None
    if (
        isinstance(night, dict)
        and night.get("how") == "time"
        and night.get("from") == night.get("to")
    ):
        value = {**value, "night_on": {**night, "how": "hand"}}  # It never came on anyway.
    return _checked(_UPGRADE, value)


def blank_settings() -> Settings:
    """Settings with nothing chosen yet."""
    return check_settings({})


# ---------- Links ----------


class Link(NamedTuple):
    """One choice: what it is for, the area it is in, and the link."""

    use: str
    area: dict[str, Any] | None
    ref: Ref


def links(settings: Settings) -> Iterator[Link]:
    """Walk through every link in the settings."""
    for area in settings["areas"]:
        for use in AREA_USES:
            for ref in area[use]:
                yield Link(use, area, ref)
        for sounder in area["sirens"]:
            yield Link("sirens", area, sounder["ref"])
    for sounder in settings["sirens"]:
        yield Link("sirens", None, sounder["ref"])
    for mode in ("night", "away"):
        for speaker in settings[mode]["speakers"]:
            yield Link("speakers", None, speaker["ref"])
    for person in settings["people"]:
        for ref in person["refs"]:
            yield Link("person", None, ref)
    for ref in settings["upstairs"]:
        yield Link("upstairs", None, ref)
    for tablet in settings["tablets"]:
        for use in ("screen", "battery", "charger"):
            if tablet[use]:
                yield Link(use, None, tablet[use])
        for ref in tablet["wake"]:
            yield Link("wake", None, ref)
    for show in settings["shows"]:
        yield Link("show", None, show["when"])
        yield Link("show", None, show["camera"])
    for use, ref in (
        ("voice", settings["voice"]),
        ("follow", settings["night_on"]["follow"]),
        ("ai", settings["ai"]["ref"]),
        *(("script", ref) for ref in settings["scripts"].values()),
    ):
        if ref:
            yield Link(use, None, ref)


def rebind_settings(hass: HomeAssistant, settings: Settings) -> bool:
    """Keep every link's ID and name current. Return whether anything changed."""
    registry = er.async_get(hass)
    changed = False
    for link in links(settings):
        changed |= _rebind(registry, link.ref)
    return changed


def _rebind(registry: er.EntityRegistry, ref: Ref) -> bool:
    entry = find_entry(registry, ref)
    if entry is None or (ref.get("id"), ref["entity_id"]) == (entry.id, entry.entity_id):
        return False
    ref["id"], ref["entity_id"] = entry.id, entry.entity_id
    return True


def ref_key(ref: Ref) -> str:
    """A name for a link that a rename doesn't change."""
    return ref.get("id") or ref["entity_id"]


def device_key(hass: HomeAssistant, ref: Ref) -> str:
    """The physical device behind a link.

    A camera's movement and person sensors are one device, so they can never confirm
    each other. A zone of an alarm panel that was given its own area counts by itself.
    """
    entry = find_entry(er.async_get(hass), ref)
    if entry is None or entry.device_id is None:
        return entry.id if entry else ref_key(ref)
    device = dr.async_get(hass).async_get(entry.device_id)
    if entry.area_id and (device is None or entry.area_id != device.area_id):
        return f"{entry.device_id}/{entry.area_id}"
    return entry.device_id


def on_a_camera(hass: HomeAssistant, device: str) -> bool:
    """Whether what a device_key names is a camera, so light can look like movement to it."""
    entries = er.async_entries_for_device(
        er.async_get(hass), device.partition("/")[0], include_disabled_entities=True
    )
    return any(entry.domain == "camera" for entry in entries)


def ref_name(hass: HomeAssistant, ref: Ref) -> str:
    """What people call the entity."""
    entry = find_entry(er.async_get(hass), ref)
    entity_id = entry.entity_id if entry else ref["entity_id"]
    state = hass.states.get(entity_id)
    if state and (name := state.attributes.get(ATTR_FRIENDLY_NAME)):
        return str(name)
    if entry and (name := entry.name or entry.original_name):
        return str(name)
    return split_entity_id(entity_id)[1].replace("_", " ").capitalize()


def answering(state: State | None) -> bool:
    """Whether an entity is there and says something."""
    return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN, "")


class Links:
    """Follows chosen entities through renames, and passes on what they say."""

    def __init__(
        self,
        hass: HomeAssistant,
        refs: Iterable[Ref],
        changed: Callable[[str, State | None], None],
    ) -> None:
        """Prepare. `changed` gets the link's key and its state, or None when it's gone."""
        self._hass = hass
        self._refs = {ref_key(ref): dict(ref) for ref in refs}
        self._changed = changed
        self._keys: dict[str, list[str]] = {}
        self._stops: list[CALLBACK_TYPE] = []
        self._unsub: CALLBACK_TYPE | None = None

    @callback
    def start(self) -> None:
        """Begin following."""
        self._follow()
        self._stops.append(
            self._hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed)
        )

    @callback
    def stop(self) -> None:
        """Stop following."""
        while self._stops:
            self._stops.pop()()
        if self._unsub:
            self._unsub()
            self._unsub = None

    def state(self, key: str) -> State | None:
        """What the entity says now."""
        return self._hass.states.get(self._refs[key]["entity_id"])

    def ref(self, key: str) -> Ref:
        """The link, with its current name."""
        return self._refs[key]

    @callback
    def _follow(self) -> None:
        registry = er.async_get(self._hass)
        keys: dict[str, list[str]] = {}
        for key, ref in self._refs.items():
            _rebind(registry, ref)
            keys.setdefault(ref["entity_id"], []).append(key)
        self._keys = keys
        if self._unsub:
            self._unsub()
        self._unsub = async_track_state_change_event(self._hass, keys, self._state_changed)

    @callback
    def _state_changed(self, event: Event[EventStateChangedData]) -> None:
        for key in self._keys.get(event.data["entity_id"], ()):
            self._changed(key, event.data["new_state"])

    @callback
    def _registry_changed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        names = {event.data["entity_id"], event.data.get("old_entity_id")}
        if names.isdisjoint(self._keys):
            return
        before = {key: ref["entity_id"] for key, ref in self._refs.items()}
        self._follow()
        for key, entity_id in before.items():
            if self._refs[key]["entity_id"] != entity_id:
                self._changed(key, self.state(key))


class Startup:
    """Knows when Home Assistant started, because devices come back in any order."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare. Nothing needs waiting for when Home Assistant is already up."""
        self._hass = hass
        self.at: float | None = 0.0 if hass.state is CoreState.running else None
        self._stop: CALLBACK_TYPE | None = None

    @callback
    def start(self) -> None:
        """Wait for Home Assistant to start, if it hasn't."""
        if self.at is None:
            self._stop = async_at_started(self._hass, self._started)

    @callback
    def stop(self) -> None:
        """Stop waiting."""
        if self._stop:
            self._stop()
            self._stop = None

    @callback
    def _started(self, _hass: HomeAssistant) -> None:
        self.at = dt_util.utcnow().timestamp()

    def settling(self, now: float) -> bool:
        """The first 60 seconds, when nothing a device says is news."""
        return self.at is None or now < self.at + 60

    def failed(self, silent_since: float, now: float) -> bool:
        """Silent for 3 minutes, or 10 after a start."""
        return self.at is not None and now >= max(silent_since + 180, self.at + 600)


# ---------- Where a tracker says something is ----------


class Place(NamedTuple):
    """What one person or tracker entity says."""

    home: bool | None  # None when it says nothing.
    seen: float | None = None  # When it was last sure. None when age doesn't matter.
    own_time: bool = False  # Whether the tracker itself said when.


def read_place(hass: HomeAssistant, state: State | None) -> Place:
    """Read a person, a phone, a Life360 kind of tracker or a router tracker."""
    if not answering(state):
        return Place(None)
    home_zone = hass.states.get("zone.home")
    home = (
        state.state.casefold() == STATE_HOME
        or (home_zone is not None and state.state == home_zone.name)
        # In a smaller zone inside the home one, such as the garden.
        or "zone.home" in (state.attributes.get("in_zones") or ())
    )
    # A person only repeats what one of their trackers said.
    source = hass.states.get(state.attributes.get("source") or "")
    tracker = source if answering(source) else state
    kind = tracker.attributes.get("source_type")
    if kind != "gps" and (kind is not None or "latitude" not in tracker.attributes):
        return Place(home)
    seen = _timestamp(tracker.attributes.get("last_seen"))
    if seen is None:
        return Place(home, tracker.last_reported.timestamp())
    return Place(home, seen, True)


def _timestamp(value: Any) -> float | None:
    try:
        if isinstance(value, str):
            value = dt_util.parse_datetime(value) or float(value)
        if isinstance(value, datetime):
            return dt_util.as_utc(value).timestamp()
        value = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return value / 1000 if value > 1e11 else value


# ---------- For the rules ----------


def to_config(hass: HomeAssistant, settings: Settings, now: float) -> Config:
    """Turn the settings into what the rules need."""
    practice = settings["practice"]
    until = None
    if practice["on"]:
        until = practice["until"] or now + practice["days"] * 86400
    modes = {
        "both": frozenset({Mode.NIGHT, Mode.AWAY}),
        "night": frozenset({Mode.NIGHT}),
        "away": frozenset({Mode.AWAY}),
    }
    return Config(
        areas=tuple(
            Area(
                id=area["id"],
                name=area["name"],
                kind=Kind(area["kind"]),
                modes=modes[area["when"]],
                first=(area["times"] or settings)["first"],
                second=(area["times"] or settings)["second"],
                hand_siren=area["hand_siren"] and bool(area["sirens"]),
            )
            for area in settings["areas"]
        ),
        entry_seconds=settings["entry_seconds"],
        siren_seconds=settings["siren_minutes"] * 60,
        signs=settings["signs"],
        movers=settings["movers"],
        has_upstairs=bool(settings["upstairs"]),
        practice_until=until if until and until > now else None,
        sounders=bool(settings["sirens"]),
    )


# ---------- The file ----------


class _File(Store[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, key: str = f"{DOMAIN}.security") -> None:
        super().__init__(hass, _VERSION, key, minor_version=_MINOR, atomic_writes=True)

    async def _async_migrate_func(self, old_major: int, old_minor: int, data: Any) -> Any:
        return data  # SettingsStore fills in whatever is missing.


class SettingsStore:
    """Keeps the settings."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare."""
        self.hass = hass
        self.settings = blank_settings()
        self.revision = 0
        # A sentence when the file couldn't be used. Nothing is guarded until an
        # administrator saves again, so the page must say so.
        self.damaged: str | None = None
        self._file = _File(hass)
        self._stops: list[CALLBACK_TYPE] = []

    async def async_start(self) -> None:
        """Load the settings, then keep their links current."""
        await self._load()
        bus = self.hass.bus
        self._stops = [
            bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed),
            bus.async_listen(EVENT_HOMEASSISTANT_STARTED, self._registry_changed),
        ]

    async def async_stop(self) -> None:
        """Stop, with everything saved."""
        while self._stops:
            self._stops.pop()()
        if self.revision:
            await self._file.async_save(self._data())

    async def _load(self) -> None:
        there = await self.hass.async_add_executor_job(os.path.exists, self._file.path)
        saved: Any = None
        try:
            saved = await self._file.async_load()
            if saved is not None:
                self.settings = upgrade_settings(saved["settings"])
                self.revision = int(saved["revision"])
                self.damaged = saved.get("damaged")
                if rebind_settings(self.hass, self.settings):
                    self._save_soon()
                return
            if not there:
                return
            reason = "It couldn’t be read."
        except (HomeAssistantError, AttributeError, KeyError, TypeError, ValueError) as err:
            reason = str(err)
        _LOGGER.error(
            "The saved security settings can't be used, so nothing is guarded until they are "
            "set up again. The old file is kept beside it: %s",
            reason,
        )
        self.settings = blank_settings()
        self.damaged = (
            "The saved security settings couldn’t be used, so Lookout isn’t guarding anything. "
            "Open Setup to put them right, or restore a backup."
        )
        if not await self._keep_aside():
            return  # Leave the file as it is, and don't write over it.
        self.revision = 1
        # Written down, so another restart doesn't make it look like a new installation.
        await self._file.async_save(self._data())

    async def _keep_aside(self) -> bool:
        def move() -> bool:
            path = self._file.path
            try:
                if os.path.exists(path):
                    os.replace(path, f"{path}_unusable")
            except OSError as err:
                _LOGGER.error("The unusable security settings couldn't be moved: %s", err)
                return False
            return True

        return await self.hass.async_add_executor_job(move)

    def _data(self) -> dict[str, Any]:
        data = {"revision": self.revision, "settings": self.settings}
        return {**data, "damaged": self.damaged} if self.damaged else data

    @callback
    def _save_soon(self) -> None:
        self._file.async_delay_save(self._data, _WRITE_DELAY)

    @callback
    def _registry_changed(self, _event: Event) -> None:
        if rebind_settings(self.hass, self.settings):
            self._save_soon()

    async def async_save(self, revision: int, value: Any) -> int:
        """Save edited settings, unless newer ones were saved meanwhile."""
        if revision != self.revision:
            raise SettingsConflict(
                "Someone else changed the settings while you were editing. Nothing was saved."
            )
        settings = check_settings(value)
        self._check_links(settings)
        rebind_settings(self.hass, settings)
        settings = check_settings(settings)  # An ID may have led to another kind of entity.
        self._keep_practice(settings)
        return await self._replace(settings)

    async def async_finish(self) -> int:
        """Setup is finished. Practice starts now, if it was chosen."""
        settings = check_settings(self.settings)
        settings["finished"] = True
        practice = settings["practice"]
        practice["until"] = _practice_end(practice) if practice["on"] else None
        return await self._replace(settings)

    async def _replace(self, settings: Settings) -> int:
        # Nothing waits between the revision check and here, so two saves can't both pass.
        if self.damaged and not self.revision:
            await self._keep_aside()
        self.settings = settings
        self.revision += 1
        self.damaged = None
        await self._file.async_save(self._data())
        return self.revision

    def _check_links(self, settings: Settings) -> None:
        registry = er.async_get(self.hass)
        before = [link.ref for link in links(self.settings)]
        allowed = {ref["entity_id"] for ref in before} | {ref["id"] for ref in before if ref["id"]}
        for _, _, ref in links(settings):
            entry = find_entry(registry, ref)
            if entry and entry.platform == DOMAIN:
                raise SettingsError(f"{entry.entity_id} is Lookout’s own, so it can’t watch it.")
            if entry or self.hass.states.get(ref["entity_id"]):
                continue
            if ref["entity_id"] not in allowed and ref["id"] not in allowed:
                raise SettingsError(f"{ref['entity_id']} isn’t in Home Assistant.")

    def _keep_practice(self, settings: Settings) -> None:
        """When setup finished and practice ends are not for a page to make up.

        A page sends the end back as it was, or null when practice was changed.
        """
        old, new = self.settings["practice"], settings["practice"]
        settings["finished"] = self.settings["finished"]
        if not settings["finished"] or not new["on"]:
            new["until"] = None
        elif new["until"] and old["until"] and new["days"] == old["days"]:
            new["until"] = old["until"]
        else:
            new["until"] = _practice_end(new)


def _practice_end(practice: dict[str, Any]) -> float:
    return dt_util.utcnow().timestamp() + practice["days"] * 86400


async def async_forget_settings(hass: HomeAssistant) -> None:
    """Delete the saved settings."""
    await _File(hass).async_remove()


# ---------- What Setup shows ----------


@callback
def setup_options(hass: HomeAssistant, users: Iterable[Any]) -> dict[str, Any]:
    """Everything a person can choose from."""
    registry = er.async_get(hass)
    entities = []
    for entry in registry.entities.values():
        if entry.domain not in _USABLE or entry.disabled or entry.hidden:
            continue
        if entry.platform == DOMAIN:
            continue  # Watching itself, Lookout would never go quiet.
        entities.append(
            {
                "id": entry.id,
                "entity_id": entry.entity_id,
                "name": ref_name(hass, {"id": entry.id, "entity_id": entry.entity_id}),
                "domain": entry.domain,
                "device_class": entry.device_class or entry.original_device_class,
                "area": er.async_get_effective_area_id(hass, entry),
                "platform": entry.platform,
            }
        )
    for state in hass.states.async_all(_USABLE):
        if registry.entities.get(state.entity_id) is None:
            entities.append(
                {
                    "id": None,
                    "entity_id": state.entity_id,
                    "name": state.name,
                    "domain": state.domain,
                    "device_class": state.attributes.get("device_class"),
                    "area": None,
                    "platform": None,
                }
            )
    entities.sort(key=lambda entity: (entity["name"].casefold(), entity["entity_id"]))
    phones = [{"id": device.id, "name": _device_name(device)} for device in _phones(hass)]
    return {
        "entities": entities,
        "phones": sorted(phones, key=lambda phone: phone["name"].casefold()),
        "users": [
            {"id": user.id, "name": user.name or "", "admin": user.is_admin}
            for user in users
            if user.is_active and not user.system_generated
        ],
        "voices": [entity for entity in entities if entity["domain"] == "tts"],
    }


def _phones(hass: HomeAssistant) -> list[dr.DeviceEntry]:
    registry = dr.async_get(hass)
    return [
        device
        for entry in hass.config_entries.async_entries("mobile_app")
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
        if not device.disabled
    ]


def _device_name(device: dr.DeviceEntry) -> str:
    return device.name_by_user or device.name or "Phone"


type _Problem = tuple[str | None, str]  # The setting that puts it right, and what to say.


@callback
def setup_checks(
    hass: HomeAssistant, settings: Settings, code_set: bool | None = None
) -> list[dict[str, Any]]:
    """Look for what would stop Lookout doing its job. Pass code_set to check the code too.

    "step", "area" and "field" say where in Setup to put a problem right.
    """
    checks: list[dict[str, Any]] = []

    def add(
        name: str, step: str | None, problems: list[_Problem], fine: str, area: str | None = None
    ) -> None:
        for field, text in dict.fromkeys(problems) or {(None, fine): None}:
            check = {"ok": not problems, "name": name, "text": text}
            where = {"step": step, "area": area, "field": field}
            checks.append(check | {key: value for key, value in where.items() if value})

    def offline(field: str | None, refs: Iterable[Ref]) -> list[_Problem]:
        return [(field, text) for ref in refs if (text := _offline(hass, ref))]

    fine = "Everything here is answering."
    if not settings["areas"]:
        add("Areas", "areas", [(None, "No areas have been added, so nothing is watched.")], "")
    for area in settings["areas"]:
        problems: list[_Problem] = [
            problem
            for use, inside, ref in links(settings)
            if inside is area
            for problem in offline(use, [ref])
        ]
        sees = area["people"] or area["movement"]
        kind = Kind(area["kind"])
        if kind == Kind.WAY_IN and not area["opens"]:
            text = "There is no sensor or lock here, so Lookout can’t tell if it opens."
            problems.append(("opens", text))
        elif kind == Kind.CAR and not (sees or area["opens"]):
            problems.append(("opens", "Nothing here watches the car."))
        elif kind not in (Kind.WAY_IN, Kind.CAR) and not sees:
            problems.append(("people", "Nothing here can see anyone."))
        if kind == Kind.CAR and not area["location"]:
            text = (
                "This car has no location, so Lookout can’t tell when it’s out. "
                "It will always be watched."
            )
            problems.append(("location", text))
        problems += [("location", text) for text in _old_locations(hass, area["location"])]
        if area["room_lights"] and not any(
            on_a_camera(hass, device_key(hass, ref)) for ref in area["movement"]
        ):
            text = (
                "None of the movement sensors chosen here belongs to a camera, so the lights "
                "that can set off the camera make no difference. Take them out."
            )
            problems.append(("room_lights", text))
        if area["hand_siren"] and not area["sirens"]:
            text = "The siren button is on, but no siren has been chosen for it."
            problems.append(("sirens", text))
        add(area["name"], "areas", problems, fine, area["id"])

    add("Indoors", "areas", _indoors(hass, settings), "Lookout can confirm someone is inside.")
    if upstairs := settings["upstairs"]:
        add("Upstairs", "modes", offline("upstairs", upstairs), fine)
    elif any(area["kind"] == Kind.INSIDE and area["when"] != "away" for area in settings["areas"]):
        # A choice, not a fault, but one people should know about.
        text = (
            "There is no sensor upstairs, so at night movement inside only counts "
            "after a door opens."
        )
        add("Upstairs", "modes", [], text)

    phones = {device.id for device in _phones(hass)}
    problems = []
    for mode in ("night", "away"):
        if not settings[mode]["phones"]:
            text = f"No phone has been chosen for {mode.capitalize()}."
            problems.append((f"{mode}_phones", text))
    for field, chosen in (
        ("night_phones", settings["night"]["phones"]),
        ("away_phones", settings["away"]["phones"]),
        ("backup", settings["backup"]),
    ):
        if set(chosen) - phones:
            problems.append((field, "A chosen phone is no longer in Home Assistant."))
    add("Phones", "sound", problems, "Phones have been chosen.")

    problems = offline("sirens", [sounder["ref"] for sounder in settings["sirens"]])
    if not settings["sirens"]:
        text = "No siren has been chosen, so a break-in only alerts phones and speakers."
        problems.append(("sirens", text))
    problems += _outside_sirens(hass, settings)
    add("Sirens", "sound", problems, "Ready to sound.")
    problems = [
        problem
        for mode in ("night", "away")
        for speaker in settings[mode]["speakers"]
        for problem in offline(f"{mode}_speakers", [speaker["ref"]])
    ]
    if settings["voice"]:
        problems += offline("voice", [settings["voice"]])
    if settings["night"]["speakers"] or settings["away"]["speakers"]:
        add("Speakers", "sound", problems, "Ready to speak.")

    if code_set is not None:
        text = "No code has been set, so only administrators can turn Lookout off."
        add("Code", "modes", [] if code_set else [("code", text)], "A code has been set.")

    if not settings["people"]:
        text = "Nobody has been added, so Lookout can’t tell when everyone is out."
        add("People", "modes", [("people", text)], "")
    for person in settings["people"]:
        field = f"people/{person['id']}"
        problems = offline(field, person["refs"])
        problems += [(field, text) for text in _old_locations(hass, person["refs"])]
        if not person["refs"]:
            text = f"{person['name']} has no tracker, so Lookout can’t tell when everyone is out."
            problems.append((field, text))
        add(person["name"], "modes", problems, "Lookout can tell if they’re home.")

    night_on = settings["night_on"]
    if night_on["how"] == "follow":
        if night_on["follow"]:
            problems = offline("night_on", [night_on["follow"]])
        else:
            text = "Nothing has been chosen to follow, so Night won’t turn on by itself."
            problems = [("night_on", text)]
        add("Turning on at night", "modes", problems, "Lookout can follow it.")
    if settings["ai"]["on"]:
        ref = settings["ai"]["ref"]
        problems = offline("ai", [ref]) if ref else [("ai", "No AI has been chosen.")]
        add("AI", "strict", problems, "Ready to help.")
    for name, step, field, uses in (
        ("Scripts", "sound", "scripts", ("script",)),
        ("Wall tablets", "tablets", "tablets", TABLET_USES),
    ):
        if refs := [link.ref for link in links(settings) if link.use in uses]:
            add(name, step, offline(field, refs), fine)
    return checks


def _offline(hass: HomeAssistant, ref: Ref) -> str | None:
    entity_id, gone = resolve_ref(hass, ref)
    name = ref_name(hass, ref)
    if gone == "disabled":
        return f"{name} is turned off in Home Assistant."
    state = hass.states.get(entity_id) if entity_id else None
    if gone or state is None:
        return f"{name} is no longer in Home Assistant."
    if state.state == STATE_UNAVAILABLE:
        return f"{name} isn’t answering."
    # These say "unknown" until they are first used.
    if state.state == STATE_UNKNOWN and state.domain in (*OPENS, *PEOPLE):
        return f"{name} hasn’t reported anything yet."
    return None


def _old_locations(hass: HomeAssistant, refs: Iterable[Ref]) -> Iterator[str]:
    for ref in refs:
        entity_id = resolve_ref(hass, ref)[0]
        place = read_place(hass, hass.states.get(entity_id) if entity_id else None)
        if place.home is None or place.seen is None:
            continue
        age = dt_util.utcnow().timestamp() - place.seen
        if age > (_VERY_OLD if place.home else OLD_LOCATION):
            hours = int(age // 3600)
            yield f"{ref_name(hass, ref)} hasn’t updated its location for {hours} hours."


def _outside_sirens(hass: HomeAssistant, settings: Settings) -> list[_Problem]:
    """Break-in sirens that look as if they are outside."""
    registry = er.async_get(hass)

    def room(ref: Ref) -> str | None:
        entry = find_entry(registry, ref)
        return er.async_get_effective_area_id(hass, entry) if entry else None

    chosen, outside, inside = set(), set(), set()
    for use, area, ref in links(settings):
        if area is None:
            continue
        if area["kind"] not in (Kind.FRONT, Kind.PRIVATE, Kind.CAR):
            inside.add(room(ref))
            continue
        outside.add(room(ref))
        if use == "sirens":
            chosen.add(device_key(hass, ref))
    rooms = outside - inside - {None}
    return [
        (
            "sirens",
            f"{ref_name(hass, ref)} looks like it’s outside. It would sound for a break-in "
            "and may disturb neighbours.",
        )
        for ref in (sounder["ref"] for sounder in settings["sirens"])
        if device_key(hass, ref) in chosen or room(ref) in rooms
    ]


def _indoors(hass: HomeAssistant, settings: Settings) -> list[_Problem]:
    people, every = set(), set()
    for use, area, ref in links(settings):
        if area and area["kind"] == Kind.INSIDE and use in ("people", "movement"):
            every.add(device_key(hass, ref))
            if use == "people":
                people.add(device_key(hass, ref))
    if not every:
        text = "Nothing watches indoors, so Lookout can’t confirm a break-in."
    elif settings["signs"] == 1:
        return []
    elif len(every) == 1:
        text = (
            "Only one device watches indoors. It takes two to confirm someone is inside, "
            "so sirens won’t sound unless a door opens too."
        )
    elif settings["movers"] and len(people) < 2:
        text = (
            "With pets or a robot vacuum, it takes two devices that spot people to confirm "
            "someone is inside, so sirens won’t sound unless a door opens too."
        )
    else:
        return []
    return [(None, text)]
