"""The security rules: part 2 of docs/ARCHITECTURE.md.

Plain Python that never sleeps and never reads a clock. Everything that happens later is
a deadline in `_deadlines`, and `_advance` meets them one at a time, in order of time.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from typing import Any

from .state import Inner, Loose, On, Out, Sign, Siren, State, Track, dump, load, shift
from .types import (
    Action,
    Area,
    Arrived,
    CarHome,
    Clear,
    Config,
    Device,
    Event,
    Kind,
    Level,
    LightFlash,
    LightOn,
    LightRestore,
    LightsChanged,
    Mode,
    ModeIs,
    Opened,
    Press,
    Pressed,
    Quieten,
    Record,
    Seen,
    SetMode,
    SirenOff,
    SirenOn,
    Snapshot,
    Step,
    Tell,
    Upstairs,
)

LEAVING_SECONDS = 120  # After Away is turned on by hand. Inside isn't watched until then.
AWAY_WAIT = 60  # The same when nobody was there to leave, and after a restart.
INDOORS_SECONDS = 60  # A door opened this soon after movement indoors was opened from indoors.
UPSTAIRS_SECONDS = 120  # Someone who has just moved upstairs may be on their way down.
HAND_SIREN_SECONDS = 60
CAR_SECONDS = 300
OUT_SECONDS = 12 * 3600  # Longer ago than this, whoever went out isn't still out.
TRAP_SECONDS = 300  # After a door with no code, movement inside is a break-in for this long.
LOOSE_SECONDS = 4 * 3600  # A door with no code that opens again this soon may be the wind.
STUCK_SECONDS = 3 * 3600  # Seen without a break for this long may be a stuck sensor. Films end.
ONE_SIGN_SECONDS = 600
LIGHTS_SECONDS = 15  # A camera can take a change of light for movement for this long.
CHECKING_SECONDS = 600
BREAK_IN_SECONDS = 1800  # With nothing seen.
SHOT_SECONDS = 10
SHOTS = 6
CLOCK_JITTER = 5  # A clock put back further than this moves every deadline with it.
ALMOST = 1e-3  # Seconds. Unix times lose the last digits of a fraction.

LEVELS = list(Level)
COUNTING = (Level.ENTRY, Level.WARNING)
SERIOUS = (Level.ENTRY, Level.WARNING, Level.BREAK_IN, Level.CHECKING)
BREAK_IN_SIRENS = ""


class Engine:
    """Decides what to do about what happens. The caller does it."""

    def __init__(self, config: Config, memory: dict[str, Any] | None, now: float) -> None:
        self._use(config)
        self._out: list[Action] = []
        self._real = now  # The caller's time. A late tick works through earlier ones.
        self._started = memory is None
        self._since: tuple[float, dict[tuple[str, str], float]] = 0.0, {}  # See reconfigure.
        self._unreadable = False
        self._s = State(now=now, since=now)
        if memory is not None:
            try:
                self._s = load(copy.deepcopy(memory))
            except AttributeError, KeyError, TypeError, ValueError:
                self._unreadable = True

    # ---------- What the caller uses ----------

    def handle(self, event: Event, now: float) -> list[Action]:
        now = self._begin(now)
        # Whoever says it's them comes before a countdown that ran out but wasn't acted on.
        if not (self._calls_off(event) and self._counting()):
            self._advance(now, including=False)
        self._s.now = now
        match event:
            case SetMode():
                self._set_mode(event.mode, event.by, event.automatic)
            case Seen():
                self._seen(event)
            case LightsChanged():
                self._s.lights[event.area] = now
            case Opened():
                self._opened(event)
            case Upstairs():
                self._upstairs(event)
            case Arrived():
                self._arrived()
            case CarHome():
                self._car_home(event)
            case Device():
                self._device(event)
            case Pressed():
                self._pressed(event)
            case Quieten():
                self._quieten(event.area)
        self._advance(now)
        return self._finish(now)

    def tick(self, now: float) -> list[Action]:
        now = self._begin(now)
        self._advance(now)
        return self._finish(now)

    def wake_at(self) -> float | None:
        if not self._started:
            return self._s.now
        return min((when for when, _ in self._deadlines()), default=None)

    def start(self, now: float) -> list[Action]:
        if self._started:
            return []
        now = self._begin(now, starting=True)
        self._restart(now)
        self._advance(now)
        return self._finish(now)

    def reconfigure(
        self,
        config: Config,
        now: float,
        devices: set[str] | None = None,
        doors: dict[str, set[str]] | None = None,
    ) -> list[Action]:
        """Use new settings. devices is everything still followed, and doors those of each area."""
        now = self._begin(now)
        self._advance(now)
        self._s.now = now
        self._use(config)
        s = self._s
        since = {(a, d): on.at for a, devices in s.seen.items() for d, on in devices.items()}
        self._since = now, since
        self._forget_seen(now)  # Whoever is seen now is told again.
        if devices is not None:
            self._keep_only(devices, doors or {})
        self._fit()
        self._advance(now)
        return self._finish(now)

    def memory(self) -> dict[str, Any]:
        return dump(self._s)

    def view(self, now: float) -> dict[str, Any]:
        s = self._s
        practice = self._config.practice_until
        inner = s.inner
        countdown = None
        if inner is not None and inner.level in COUNTING:
            countdown = {
                "kind": str(inner.level),
                "ends": inner.ends,
                "seconds": inner.seconds,
            }
        sirens = None
        if s.sirens:
            area = BREAK_IN_SIRENS if BREAK_IN_SIRENS in s.sirens else next(iter(s.sirens))
            siren = s.sirens[area]
            sirens = {"until": siren.until, "area": area or None, "started": siren.started}
        return {
            "mode": str(s.mode),
            "level": str(s.level),
            "since": s.since,
            "practice_until": practice if practice is not None and now < practice else None,
            "countdown": countdown,
            "sirens": sirens,
            "hold_until": s.hold_until if s.hold_until and now < s.hold_until else None,
            "inside": s.inside,
            "blocked": self._blocked(now),
            "moved": max(s.moved_anywhere or 0.0, s.upstairs_moved or 0.0),
            "incident": self._view_incident(now),
            "areas": [self._view_area(area) for area in self._config.areas],
        }

    # ---------- Time ----------

    def _begin(self, now: float, starting: bool = False) -> float:
        s = self._s
        self._out = []
        if now < s.now - CLOCK_JITTER:
            shift(s, now - s.now)
        now = max(now, s.now)
        self._real = now
        if not self._started and not starting:
            self._restart(now)
        return now

    def _finish(self, now: float) -> list[Action]:
        s = self._s
        s.now = now
        level = self._level()
        if level != s.level:
            s.level = level
            s.since = now
        live = {s.outside, s.inner.incident if s.inner else None, *s.car_incidents.values()}
        s.log = {incident: log for incident, log in s.log.items() if incident in live}
        out, self._out = self._out, []
        return out

    def _advance(self, now: float, including: bool = True) -> None:
        """Meet every deadline up to now, each at its own time."""
        while True:
            due = min(self._deadlines(), key=lambda deadline: deadline[0], default=None)
            if due is None or due[0] > now or (due[0] == now and not including):
                return
            when, act = due
            self._s.now = max(self._s.now, when)
            act()

    def _deadlines(self) -> Iterator[tuple[float, Callable[[], None]]]:
        """Everything still to come. At the same moment, the first one here goes first."""
        s = self._s
        for area, siren in s.sirens.items():
            yield siren.until, lambda area=area: self._sirens_end([area])
        if s.hold_until is not None:
            yield s.hold_until, self._hold_ends
        watching_from = self._watching_from()
        if watching_from is not None:
            yield watching_from, self._start_watching
        inner = s.inner
        if inner is not None:
            if inner.shot is not None:
                yield inner.shot, self._shoot
            if inner.level is Level.BREAK_IN:
                quiet_from = max(inner.started, s.last_seen)
                if BREAK_IN_SIRENS not in s.sirens:
                    yield quiet_from + BREAK_IN_SECONDS, self._end_inner
            elif inner.ends is not None:
                yield inner.ends, self._stage_ends
        for area, devices in s.seen.items():
            for device, on in devices.items():
                if on.lights_until is not None:
                    yield (
                        on.lights_until,
                        lambda area=area, device=device: self._not_the_lights(area, device),
                    )
        for device, loose in s.loose.items():
            if loose.again and not loose.stands and device in s.open.get(loose.area, ()):
                yield loose.at + TRAP_SECONDS, lambda device=device: self._stands_open(device)
        for area, told in s.cars.items():
            yield told + CAR_SECONDS, lambda area=area: self._car_over(area)
        for area, track in s.tracks.items():
            if track.off is not None:
                yield (
                    track.off + self._config.resume_seconds,
                    lambda area=area: self._end_track(area, left=True),
                )
            elif s.hold_until is None and track.fired < 2:
                limit = self._areas[area].second if track.fired else self._areas[area].first
                wait = max(0.0, limit - track.count) / self._speed(area)
                yield track.at + wait, lambda area=area: self._stayed(area)

    # ---------- Modes ----------

    def _set_mode(
        self, mode: Mode, by: str = "", automatic: bool = False, pressed: bool = False
    ) -> None:
        """Change the mode. pressed: a button did this, and is in the history already."""
        s = self._s
        if mode == s.mode or (automatic and self._level() in SERIOUS):
            return
        if mode is Mode.OFF and s.inner is not None and not pressed:
            # So what happened inside says how it ended, too.
            inner = s.inner
            self._record("turned_off", area=inner.area, incident=inner.incident, params={"by": by})
        watched_before = {area.id for area in self._config.areas if self._watched(area)}
        s.mode = mode
        s.leaving_until = None
        if mode is Mode.OFF:
            self._all_over()
        self._do(ModeIs(mode, by))
        self._record("mode", params={"mode": str(mode), "by": by})
        if mode is Mode.OFF:
            return
        inner = s.inner
        # Going from Night to Away needs no code, so it can't be a way to stop the sirens.
        if inner is not None and BREAK_IN_SIRENS not in s.sirens:
            if inner.level in (Level.BREAK_IN, Level.CHECKING):
                self._end_inner()
        for area in self._config.areas:
            if area.id in watched_before:
                if not self._watched(area) and area.id in s.tracks:
                    self._end_track(area.id)
            else:
                for on in s.seen.get(area.id, {}).values():
                    on.counts = False
            if (
                area.kind is Kind.WAY_IN
                and self._watched(area)
                and s.open.get(area.id)
                and not self._counting()
            ):
                self._tell("left_open", Level.QUIET, area.id, devices=list(s.open[area.id]))
        if mode is Mode.AWAY:
            s.watch_from = s.now + (AWAY_WAIT if automatic else LEAVING_SECONDS)
            s.leaving_until = None if automatic else s.watch_from
        s.signs = {}
        s.loose = {}
        s.pet_told = False
        # Somebody may have gone out before Night came on, and be back after.
        recent = {device: out for device, out in s.out.items() if s.now - out.at <= OUT_SECONDS}
        s.out = recent if mode is Mode.NIGHT else {}
        s.gone_up = bool(s.upstairs)
        s.inside = "off"
        self._fit_inside()

    def _all_over(self) -> None:
        """The mode is Off now. Nothing is left going."""
        s = self._s
        if s.sirens:
            self._do(SirenOff())
            s.sirens = {}
        for area in list(s.tracks):
            self._end_track(area)
        for area in list(s.cars):
            self._car_over(area)
        if s.inner is not None:
            self._end_inner()
        for incident in s.showing:
            self._do(Clear(incident))
        s.showing = []
        s.signs = {}
        s.out = {}
        s.loose = {}
        s.one_sign_at = None
        s.inside = "off"

    # ---------- Seen ----------

    def _seen(self, event: Seen) -> None:
        s = self._s
        area = self._areas.get(event.area)
        if area is None or not self._usable(event.device):
            return
        devices = s.seen.setdefault(area.id, {})
        before = devices.get(event.device)
        # Cameras often notice movement first, and a moment later that it's a person.
        now_a_person = before is not None and event.on and event.person and not before.person
        if event.on == (before is not None) and not now_a_person:
            return  # It has said so already.
        track = s.tracks.get(area.id)
        if track is not None:
            track.count = self._count(area.id, s.now)
            track.at = s.now
        if event.on:
            when, since = self._since
            began = since.get((area.id, event.device), s.now) if s.now - when < 2 else s.now
            if now_a_person:
                began = before.at
            counts = before is None or before.counts or area.kind is Kind.INSIDE
            devices[event.device] = On(event.person, counts, began)
            if track is not None and event.person and counts:
                track.person = True
        else:
            del devices[event.device]
        s.changed[area.id] = s.now
        if self._watched(area):
            s.last_seen = s.now
        if area.kind is Kind.INSIDE:
            if event.on and self._perhaps_lights(area, event):
                devices[event.device].lights_until = s.lights[area.id] + LIGHTS_SECONDS
                self._record("moving_lights", area=area.id, params={"device": event.device})
            elif event.on or before.lights_until is None:
                self._seen_inside(area, event)
        elif event.on:
            if devices[event.device].counts:
                self._seen_outside(area, event)
        elif track is not None:
            self._gone_quiet(area.id, track)

    def _seen_outside(self, area: Area, event: Seen) -> None:
        s = self._s
        if not self._watched(area):
            self._only_record("seen", area.id, event.device)
            return
        if area.kind is Kind.WAY_IN and self._from_indoors():
            self._hold(car=True)
        track = s.tracks.get(area.id)
        if track is None:
            self._start_track(area.id)
            return
        gap = self._config.gap_seconds
        was_off = track.off
        track.off = None
        if was_off is not None:
            if s.now - was_off < gap:
                track.count += (s.now - was_off) / 2
            else:
                self._take_count(track)
        if event.person and track.person_off is not None:
            if s.now - track.person_off < gap:
                whole = track.person_count + s.now - track.person_off
                track.count = max(track.count, whole)
            track.person_off = None

    def _start_track(self, area: str) -> None:
        s = self._s
        if s.outside is None:
            s.outside = self._new_incident()
        person = self._speed(area) == 1.0
        track = Track(started=s.now, at=s.now, person=person)
        self._take_count(track)
        s.tracks[area] = track
        self._do(LightOn(area))
        self._do(Snapshot(area, s.outside))
        self._record("seen", Level.SEEN, area, s.outside, {"person": person})
        self._do(Step("seen", area))

    def _take_count(self, track: Track) -> None:
        """Someone who has just left another area is taken to have come here."""
        left = [t.count for t in self._s.tracks.values() if t is not track and t.off is not None]
        track.count = max([track.count, *left])

    def _pass_on(self, track: Track) -> None:
        """Whoever is still seen elsewhere may be the person who has just left here."""
        for area, other in self._s.tracks.items():
            if other.off is None:
                count = self._count(area, self._s.now)
                other.count = max(count, track.count)
                other.at = self._s.now

    def _gone_quiet(self, area: str, track: Track) -> None:
        s = self._s
        devices = s.seen.get(area, {}).values()
        if track.person_off is None and not any(on.person for on in devices if on.counts):
            track.person_off = s.now
            track.person_count = track.count
        if track.off is None and not any(on.counts for on in devices):
            track.off = s.now
            self._pass_on(track)

    def _speed(self, area: str) -> float:
        devices = self._s.seen.get(area, {}).values()
        return 1.0 if any(on.person for on in devices if on.counts) else 0.5

    def _count(self, area: str, now: float) -> float:
        track = self._s.tracks[area]
        if track.off is not None:
            return track.count
        return track.count + max(0.0, now - track.at) * self._speed(area)

    def _stayed(self, area_id: str) -> None:
        """The first or second time is up."""
        s = self._s
        area = self._areas[area_id]
        track = s.tracks[area_id]
        track.count = self._count(area_id, s.now)
        track.at = s.now
        # When both times have gone by, only the second is worth saying.
        second = track.fired == 1 or self._count(area_id, self._real) >= area.second - ALMOST
        track.fired = 2 if second else 1
        buttons = (Press.FINE, Press.HAND_SIREN) if area.hand_siren else (Press.FINE,)
        night = s.mode is Mode.NIGHT
        level = self._track_level(track)
        params = {"seconds": max(1, round(s.now - track.started)), "person": track.person}
        if second:
            loud = not track.quiet
            self._tell(
                "still_there",
                level,
                area_id,
                s.outside,
                urgent=loud,
                backup=loud,
                speak=loud and night,
                buttons=buttons,
                **params,
            )
            if loud:
                self._do(LightFlash(area_id))
        else:
            self._tell(
                "lingering",
                level,
                area_id,
                s.outside,
                speak=night and not track.quiet,
                buttons=buttons,
                **params,
            )
        key = "still_there" if second else "lingering"
        self._record(key, level, area_id, s.outside, params)
        self._do(Snapshot(area_id, s.outside))
        self._do(Step("second" if second else "first", area_id))

    def _track_level(self, track: Track) -> Level:
        if track.fired == 0:
            return Level.SEEN
        return Level.URGENT if track.fired == 2 and not track.quiet else Level.LINGERING

    def _end_track(self, area: str, left: bool = False) -> None:
        s = self._s
        track = s.tracks.pop(area)
        self._do(LightRestore(area))
        if left:
            stayed = max(1, round((track.off or s.now) - track.started))
            params = {"seconds": stayed, "person": track.person}
            self._record("left", self._track_level(track), area, s.outside, params)
        if not s.tracks:
            self._clear(s.outside)
            s.outside = None
        self._do(Step("over", area))

    def _quieten(self, area: str) -> None:
        track = self._s.tracks.get(area)
        if track is not None and not track.quiet:
            track.quiet = True
            params = {"person": track.person}
            self._record("quieter", self._track_level(track), area, self._s.outside, params)

    # ---------- Hold ----------

    def _hold(self, car: bool) -> None:
        s = self._s
        s.hold_until = s.now + self._config.hold_seconds
        if car:
            s.car_hold_until = s.hold_until

    def _hold_ends(self) -> None:
        """Whoever is still outside is counted from now."""
        s = self._s
        s.hold_until = None
        for track in s.tracks.values():
            track.count = 0.0
            track.at = s.now
            track.person_off = None
        for area in self._config.areas:
            on = any(on.counts for on in s.seen.get(area.id, {}).values())
            if on and area.kind is not Kind.INSIDE and self._watched(area):
                if area.id not in s.tracks:
                    self._start_track(area.id)

    def _from_indoors(self) -> bool:
        s = self._s
        if s.mode is Mode.AWAY or s.inside == "watching":
            return self._leaving()
        inside = [area for area in self._config.areas if area.kind is Kind.INSIDE]
        seen = any(self._seen_lately(area.id) for area in inside)
        if inside and s.went_up > s.went_in and s.mode is Mode.NIGHT:
            # They went back up, so this door isn't them. But a sensor lets go within a minute or
            # two, so one that still sees somebody much later has found another.
            return seen and s.now - s.went_up > UPSTAIRS_SECONDS
        if seen:
            return True
        # Upstairs isn't the door, so it's only a guess for a home with nothing better.
        moved = s.moved_anywhere if inside else s.upstairs_moved
        return moved is not None and s.now - moved <= INDOORS_SECONDS

    def _seen_lately(self, area: str) -> list[str]:
        """What sees someone there now. Not a sensor that is stuck, or sees someone asleep."""
        now = self._s.now
        seen = self._s.seen.get(area, {})
        return [
            device
            for device, on in seen.items()
            if now - on.at <= STUCK_SECONDS and on.lights_until is None
        ]

    def _blocked(self, now: float) -> list[str]:
        """What has kept inside from being watched at Night for so long that people should know."""
        s = self._s
        if s.mode is not Mode.NIGHT or s.inside not in ("waiting", "let_off"):
            return []
        return [
            device
            for area in self._inside_areas()
            for device, on in s.seen.get(area.id, {}).items()
            if now - on.at >= STUCK_SECONDS
        ]

    def _leaving(self) -> bool:
        """Away was turned on by hand just now, and they're on their way out."""
        until = self._s.leaving_until
        return until is not None and self._s.now < until

    # ---------- Doors and cars ----------

    def _opened(self, event: Opened) -> None:
        s = self._s
        area = self._areas.get(event.area)
        if area is None or not self._usable(event.device):
            return
        devices = s.open.setdefault(area.id, [])
        known = event.device in devices
        rechecked = event.device in s.recheck
        if rechecked:
            s.recheck.remove(event.device)
        if event.on == known and not (event.on and rechecked):
            return
        s.changed[area.id] = s.now
        if not event.on:
            devices.remove(event.device)
            if event.device in s.out:
                s.out[event.device].closed = s.now
            return
        if not known:
            devices.append(event.device)
        if not self._watched(area):
            self._only_record("opened", area.id, event.device)
            if area.kind is Kind.WAY_IN and s.mode is Mode.OFF:
                self._went_or_came(event.device)
        elif area.kind is Kind.CAR:
            self._car_opened(area, event.device)
        elif area.kind is Kind.WAY_IN:
            self._way_in_opened(area, event.device)
        else:
            self._only_record("opened", area.id, event.device)

    def _car_opened(self, area: Area, device: str) -> None:
        s = self._s
        if self._leaving():
            self._record("went_out", area=area.id, params={"device": device})
            self._hold(car=True)
            return
        held = s.car_hold_until is not None and s.now < s.car_hold_until
        if held or area.id in s.car_away or area.id in s.cars:
            self._record("opened", area=area.id, params={"device": device})
            return
        incident = self._new_incident()
        s.cars[area.id] = s.now
        s.car_incidents[area.id] = incident
        night = s.mode is Mode.NIGHT
        self._tell("car_opened", Level.URGENT, area.id, incident, urgent=True, speak=night)
        self._do(LightFlash(area.id))
        self._do(Snapshot(area.id, incident))
        self._record("car_opened", Level.URGENT, area.id, incident, {"device": device})

    def _car_over(self, area: str) -> None:
        """Nothing more happened. The notification stays, for the morning."""
        del self._s.cars[area]
        self._s.car_incidents.pop(area, None)
        self._do(LightRestore(area))

    def _car_home(self, event: CarHome) -> None:
        s = self._s
        away = event.home is False
        if event.area in self._areas and away != (event.area in s.car_away):
            s.changed[event.area] = s.now
            if away:
                s.car_away.append(event.area)
            else:
                s.car_away.remove(event.area)

    def _way_in_opened(self, area: Area, device: str) -> None:
        s = self._s
        if s.inner is not None and s.inner.level in SERIOUS:
            self._add_area(area.id)
            self._record("opened", s.inner.level, area.id, s.inner.incident, {"device": device})
            return
        way = self._went_or_came(device)
        if way == "back":
            self._record("came_back", area=area.id, params={"device": device})
            if s.inside == "watching":
                self._let_off()
            return
        if way == "out" or self._leaving():
            self._record("went_out", area=area.id, params={"device": device})
            if s.mode is Mode.NIGHT:
                self._tell("went_out", Level.QUIET, area.id, device=device)
            self._hold(car=True)
            return
        seen = [each for a in self._inside_areas() for each in self._seen_lately(a.id)]
        loose = s.loose.get(device)
        if loose and s.now - loose.told <= LOOSE_SECONDS and not seen:
            self._keeps_opening(loose, device)
            return
        self._ask_code(area.id, device, seen)

    def _keeps_opening(self, loose: Loose, device: str) -> None:
        """Nobody put in the code last time, and nobody came in. It's most likely the wind.

        Nobody is woken again for the door alone, but movement inside soon after it still counts.
        """
        s = self._s
        if s.inner is not None and s.inner.trap and s.inner.device == device:
            self._end_inner()  # From now on whoever comes in gets the time to put in the code.
        if not loose.again:
            loose.again = True
            self._tell("keeps_opening", Level.QUIET, loose.area, device=device)
            self._record("keeps_opening", area=loose.area, params={"device": device})
        elif s.now - loose.at > TRAP_SECONDS:  # The history needn't have each time.
            self._record("opened", area=loose.area, params={"device": device})
        loose.at = s.now
        loose.stands = False

    def _just_opened_again(self, device: str, loose: Loose) -> bool:
        """Whether movement inside now may be somebody who came in through it."""
        standing = device in self._s.open.get(loose.area, ())
        return loose.again and (standing or self._s.now - loose.at <= TRAP_SECONDS)

    def _stands_open(self, device: str) -> None:
        """The wind may have opened it, but an open door is worth getting up for."""
        s = self._s
        loose = s.loose[device]
        loose.stands = True
        incident = self._new_incident()
        params = {"device": device}
        night = s.mode is Mode.NIGHT
        self._tell(
            "stands_open", Level.URGENT, loose.area, incident, urgent=True, speak=night, **params
        )
        self._do(Snapshot(loose.area, incident))
        self._record("stands_open", Level.URGENT, loose.area, incident, params)

    def _ask_code(self, area: str, device: str, seen: list[str], loose: bool = False) -> None:
        s = self._s
        s.loose.pop(device, None)  # Whether it's the wind is for this time to say.
        inner = self._need_inner(area, device)
        # Someone downstairs just now, though another has moved upstairs since, may be the one.
        near = s.moved_anywhere is not None and s.now - s.moved_anywhere <= INDOORS_SECONDS
        # So may someone a sensor has seen for hours, on the sofa or asleep downstairs.
        near = near or any(
            on.lights_until is None
            for a in self._inside_areas()
            for on in s.seen.get(a.id, {}).values()
        )
        inner.roused = near or (inner.roused and inner.door)
        inner.moved_area = inner.moved_device = None
        inner.door = True
        inner.arrived = False
        inner.loose = loose
        inner.seen = seen
        self._start_entry(inner)

    def _went_or_came(self, device: str) -> str | None:
        """Whether a resident went out through this door, or came back, as far as can be told."""
        s = self._s
        indoors = s.mode is not Mode.AWAY and self._from_indoors()
        out = s.out.get(device)
        # Movement inside since then means it may be somebody going out again.
        if out is not None and not (indoors and s.went_in > out.at):
            if s.mode is not Mode.OFF and s.now - out.at > self._config.hold_seconds:
                return None  # Too long to be sure. They get the countdown, then a warning.
            out.back = True
            return "back"
        if indoors:
            s.out[device] = Out(s.now)
            return "out"
        return None

    def _start_entry(self, inner: Inner) -> None:
        self._count_down(inner, Level.ENTRY, self._config.entry_seconds)
        self._tell(
            "entry",
            Level.ENTRY,
            inner.area,
            inner.incident,
            speak=True,
            buttons=(Press.ITS_ME,),
            seconds=inner.seconds,
            device=inner.device,
        )
        self._do(Snapshot(inner.area, inner.incident))
        self._record("entry", Level.ENTRY, inner.area, inner.incident, {"device": inner.device})
        self._do(Step("entry", inner.area))
        inner.stepped = True

    # ---------- Inside ----------

    def _perhaps_lights(self, area: Area, event: Seen) -> bool:
        """Whether this may be a camera noticing that Home Assistant switched the lights.

        A person, another kind of sensor, or anything beside a door or another sign always
        counts at once. That matters because a burglar can set off automatic lights.
        """
        s = self._s
        if event.person or not event.picture or s.inside != "watching" or not self._watched(area):
            return False
        switched = s.lights.get(area.id)
        if switched is None or s.now - switched >= LIGHTS_SECONDS:
            return False
        if s.inner is not None and (s.inner.trap or s.inner.level in SERIOUS):
            return False
        if any(self._just_opened_again(device, loose) for device, loose in s.loose.items()):
            return False
        pair = self._config.pair_seconds
        return not any(
            device != event.device and s.now - sign.at <= pair for device, sign in s.signs.items()
        )

    def _not_the_lights(self, area: str, device: str) -> None:
        """It has gone on for too long to be the lights, so now it counts."""
        self._s.seen[area][device].lights_until = None
        if area in self._areas:
            self._seen_inside(self._areas[area], Seen(area, device, True))

    def _seen_inside(self, area: Area, event: Seen) -> None:
        s = self._s
        s.moved_anywhere = s.now
        if event.on:
            s.went_in = s.now
            s.out = {device: out for device, out in s.out.items() if not out.back}
        if not self._watched(area):
            if event.on:
                self._record("moving_inside", area=area.id, params={"device": event.device})
            return
        s.moved = s.now
        if not event.on:
            if event.device in s.signs:
                s.signs[event.device].at = s.now  # It was seen until now.
            return
        inner = s.inner
        for device, loose in s.loose.items():
            if inner is not None and (inner.trap or inner.level in SERIOUS):
                break
            if self._just_opened_again(device, loose):
                self._ask_code(loose.area, device, [event.device], loose=True)
                s.inner.moved_area, s.inner.moved_device = area.id, event.device
                self._add_area(area.id)
                params = {"device": event.device}
                self._record("moving_inside", Level.ENTRY, area.id, s.inner.incident, params)
                return
        if inner is not None and (inner.trap or inner.level in SERIOUS):
            if event.device not in inner.seen:
                inner.seen.append(event.device)
            inner.moved_area = area.id
            inner.moved_device = event.device
            self._add_area(area.id)
            if inner.trap:
                self._door_unexplained(inner)
                return
        elif self._more(event):
            self._more_inside(area.id, event.device)
            return
        elif s.inside == "watching" and not (self._just_arrived() and s.arrival_asked):
            self._sign(area.id, event)
            return
        level = inner.level if inner else Level.QUIET
        incident = inner.incident if inner else None
        self._record("moving_inside", level, area.id, incident, {"device": event.device})

    def _sign(self, area: str, event: Seen) -> None:
        """Movement inside with nothing to explain it."""
        s = self._s
        confirmed = self._confirms(event)
        if not self._sure(event) and not confirmed:
            self._pet_or_person(area, event.device)
            return
        inner = self._need_inner(area, event.device)
        params = {"device": event.device}
        if confirmed:
            self._confirmed(inner)
            return
        inner.level = Level.URGENT
        inner.ends = s.now + ONE_SIGN_SECONDS
        inner.one_sign = True
        if event.device not in inner.seen:
            inner.seen.append(event.device)
        if s.one_sign_at is not None and s.now - s.one_sign_at < ONE_SIGN_SECONDS:
            self._record("moving_inside", Level.URGENT, area, inner.incident, params)
            return
        s.one_sign_at = s.now
        night = s.mode is Mode.NIGHT
        self._tell("one_sign", Level.URGENT, area, inner.incident, urgent=True, speak=night)
        self._do(Snapshot(area, inner.incident))
        self._record("one_sign", Level.URGENT, area, inner.incident, params)

    def _confirms(self, event: Seen) -> bool:
        """Whether this and the other signs just now are enough for the warning."""
        s = self._s
        pair = self._config.pair_seconds
        s.signs[event.device] = Sign(s.now, event.person)
        recent = [each for each in s.signs.values() if s.now - each.at <= pair]
        if self._config.signs == 1 and self._sure(event):
            return True
        # A camera can take a pet for a person, again and again, and the pet then sets off
        # everything else. Two devices are hardly ever wrong together.
        return sum(self._config.movers is False or each.person for each in recent) > 1

    def _sure(self, event: Seen) -> bool:
        """Whether this can't be a pet or a robot vacuum."""
        return event.person or not self._config.movers

    def _pet_or_person(self, area: str, device: str) -> None:
        s = self._s
        params = {"device": device}
        if s.pet_told:
            self._record("moving_inside", area=area, params=params)
            return
        s.pet_told = True
        incident = self._new_incident()
        self._tell("pet_or_person", Level.QUIET, area, incident)
        self._do(Snapshot(area, incident))
        self._record("pet_or_person", area=area, incident=incident, params=params)

    def _more(self, event: Seen) -> bool:
        """After one sign a resident got up. Is this another device?"""
        s = self._s
        inner = s.inner
        if inner is None or not inner.one_sign or inner.more or s.inside != "let_off":
            return False
        beside = s.now - (s.one_sign_at or 0) <= self._config.pair_seconds
        return event.device not in inner.seen and (self._sure(event) or beside)

    def _more_inside(self, area: str, device: str) -> None:
        """It may be the resident, so it's for them to say."""
        s = self._s
        inner = self._need_inner(area, device)
        inner.more = True
        inner.ends = s.now + ONE_SIGN_SECONDS
        self._tell(
            "more_inside",
            Level.URGENT,
            area,
            inner.incident,
            urgent=True,
            speak=s.mode is Mode.NIGHT,
            buttons=(Press.ITS_ME, Press.SOUND_AGAIN),
        )
        self._do(Snapshot(area, inner.incident))
        self._record("more_inside", Level.URGENT, area, inner.incident, {"device": device})

    def _confirmed(self, inner: Inner) -> None:
        s = self._s
        if self._just_arrived():
            self._ask_arrival(inner)
            return
        # They may be coming back through the door they left open, so ask for the code first.
        if s.mode is Mode.NIGHT and any(self._left_open(out) for out in s.out.values()):
            self._start_entry(inner)
            return
        self._warn(inner)

    def _left_open(self, out: Out) -> bool:
        return out.closed is None or self._s.now - out.closed <= self._config.pair_seconds

    def _warn(self, inner: Inner, door: bool = False) -> None:
        """The last chance to say it's them before the sirens."""
        inner.trap = False
        self._count_down(inner, Level.WARNING, self._config.warning_seconds)
        self._tell(
            "warning",
            Level.WARNING,
            inner.area,
            inner.incident,
            urgent=True,
            speak=True,
            buttons=(Press.ITS_ME,),
            seconds=inner.seconds,
            device=inner.device,
            after_door=door,
        )
        params = {"device": inner.device, "after_door": door}
        self._record("warning", Level.WARNING, inner.area, inner.incident, params)

    def _just_arrived(self) -> bool:
        s = self._s
        return s.arrived is not None and s.now - s.arrived <= self._config.hold_seconds

    def _ask_arrival(self, inner: Inner) -> None:
        inner.arrived = True
        self._s.arrival_asked = True
        self._start_entry(inner)

    def _arrived(self) -> None:
        s = self._s
        s.arrived = s.now
        s.arrival_asked = False
        self._hold(car=True)
        # A phone is often slow to say it's home. The warning may be about its owner.
        if s.inner is not None and s.inner.level is Level.WARNING and not s.inner.door:
            self._ask_arrival(s.inner)

    def _upstairs(self, event: Upstairs) -> None:
        s = self._s
        if not self._usable(event.device) or event.on == (event.device in s.upstairs):
            return
        s.upstairs_moved = s.now
        if not event.on:
            s.upstairs.remove(event.device)
            return
        s.upstairs.append(event.device)
        s.went_up = s.now
        s.gone_up = True
        if s.inner is not None:
            s.inner.roused = True
        if s.mode is Mode.NIGHT and s.inside == "watching":
            self._let_off()

    def _let_off(self) -> None:
        s = self._s
        if s.inside == "doors":
            return
        s.inside = "let_off"
        s.inside_since = s.now
        s.signs = {}

    def _watching_from(self) -> float | None:
        """When inside goes from waiting or let off to watching, if nothing moves."""
        s = self._s
        if s.inside not in ("waiting", "let_off"):
            return None
        if s.mode is Mode.AWAY:
            return s.watch_from or s.inside_since
        if any(s.seen.get(area.id) for area in self._inside_areas()):
            return None
        if s.inside == "waiting" and self._config.has_upstairs and not s.gone_up:
            return None
        still = max(s.inside_since, s.moved or 0) + self._config.settle_seconds
        return max(still, (s.upstairs_moved or 0) + UPSTAIRS_SECONDS)

    def _start_watching(self) -> None:
        self._s.inside = "watching"
        self._s.signs = {}

    # ---------- From a countdown to a break-in ----------

    def _need_inner(self, area: str, device: str) -> Inner:
        """The incident in progress, or a new one. It's now about this area."""
        s = self._s
        if s.inner is None:
            s.inner = Inner(self._new_incident(), Level.URGENT, area, device, s.now)
        s.inner.area = area
        s.inner.device = device
        s.inner.trap = False
        self._add_area(area)
        return s.inner

    def _add_area(self, area: str) -> None:
        if area not in self._s.inner.areas:
            self._s.inner.areas.append(area)

    def _counting(self) -> bool:
        return self._s.inner is not None and self._s.inner.level in COUNTING

    def _count_down(self, inner: Inner, level: Level, seconds: int) -> None:
        inner.level = level
        inner.seconds = seconds
        inner.ends = self._s.now + seconds

    def _stage_ends(self) -> None:
        inner = self._s.inner
        if inner.level is Level.WARNING:
            self._break_in(inner.moved_area or inner.area, inner.moved_device or inner.device)
        elif inner.level is not Level.ENTRY:
            if inner.level is Level.CHECKING:  # Nobody said, so whoever is in should know.
                self._tell("still_on", Level.QUIET, None)
            self._end_inner()
        elif not inner.arrived and (inner.seen or self._config.signs == 1):
            self._door_unexplained(inner)
        else:
            inner.level = Level.URGENT
            inner.ends = self._s.now + TRAP_SECONDS
            inner.trap = not inner.arrived
            if inner.trap and inner.door:
                now = self._s.now
                self._s.loose[inner.device] = Loose(now, inner.area, told=now)
            params = {"device": inner.device}
            self._tell(
                "door_no_code", Level.URGENT, inner.area, inner.incident, urgent=True, **params
            )
            self._record("door_no_code", Level.URGENT, inner.area, inner.incident, params)

    def _door_unexplained(self, inner: Inner) -> None:
        """No code, and now it's more than a door. At Night it may be a resident looking."""
        about = inner.roused or not self._config.has_upstairs or bool(self._s.out)
        about = about or inner.loose  # The wind and a cat, perhaps.
        if self._s.mode is Mode.NIGHT and about:
            self._warn(inner, door=inner.door)
        else:
            self._break_in(inner.moved_area or inner.area, inner.moved_device or inner.device)

    def _break_in(self, area: str, device: str) -> None:
        s = self._s
        inner = self._need_inner(area, device)
        inner.level = Level.BREAK_IN
        inner.started = s.now
        inner.more = False
        inner.ends = None
        until = s.now + self._config.siren_seconds
        practice = self._practice()
        if self._config.sounders and not practice and until > self._real:
            s.sirens[BREAK_IN_SIRENS] = Siren(s.now, until)
            self._do(SirenOn(None, until))
        self._tell(
            "break_in",
            Level.BREAK_IN,
            area,
            inner.incident,
            urgent=True,
            backup=True,
            speak=True,
            buttons=(Press.STOP,),
            sirens=BREAK_IN_SIRENS in s.sirens,
        )
        inner.shots_left = SHOTS
        self._shoot()
        self._record("break_in", Level.BREAK_IN, area, inner.incident, {"device": device})
        if self._config.sounders and practice:
            self._record("would_sirens", Level.BREAK_IN, area, inner.incident, practice=True)
        self._do(Step("break_in", area))
        inner.stepped = True

    def _shoot(self) -> None:
        s = self._s
        inner = s.inner
        for area in inner.areas:
            self._do(Snapshot(area, inner.incident))
        shot = s.now
        while True:  # Pictures missed by a late tick can't be taken now.
            shot += SHOT_SECONDS
            inner.shots_left -= 1
            if inner.shots_left <= 0 or shot > self._real:
                break
        inner.shot = shot if inner.shots_left > 0 else None

    def _practice(self) -> bool:
        until = self._config.practice_until
        return until is not None and self._s.now < until

    def _end_inner(self, clear: bool = False) -> None:
        """Over. The notification stays unless a person has dealt with it."""
        s = self._s
        inner = s.inner
        s.inner = None
        s.signs = {}
        if clear:
            self._clear(inner.incident)
        if inner.stepped:
            self._do(Step("over", inner.area))

    def _sirens_end(self, areas: list[str], timed_out: bool = True) -> None:
        s = self._s
        for area in areas:
            del s.sirens[area]
        self._do(SirenOff())
        # That stopped every siren. The others haven't had their time yet.
        for area, siren in s.sirens.items():
            if siren.until > self._real:
                self._do(SirenOn(area or None, siren.until))
        if timed_out and BREAK_IN_SIRENS in areas:
            inner = s.inner
            self._record(
                "sirens_timed_out",
                Level.BREAK_IN,
                inner.area if inner else None,
                inner.incident if inner else None,
            )

    # ---------- Buttons ----------

    def _calls_off(self, event: Event) -> bool:
        if isinstance(event, Pressed):
            return event.press is Press.ITS_ME
        return isinstance(event, SetMode) and event.mode is Mode.OFF and not event.automatic

    def _pressed(self, event: Pressed) -> None:
        s = self._s
        level = s.inner.level if s.inner else None
        match event.press:
            case Press.FINE:
                self._record("fine", params={"by": event.by}, incident=s.outside)
                for area in list(s.tracks):
                    self._end_track(area)
                self._hold(car=False)
            case Press.GOING_OUT:
                self._record("going_out", params={"by": event.by})
                self._hold(car=True)
            case Press.ITS_ME:
                self._its_me(event.by)
            case Press.STOP:
                self._stop(event.by)
            case Press.ALL_OK if level in (Level.BREAK_IN, Level.CHECKING):
                inner = s.inner
                self._record("all_ok", level, inner.area, inner.incident, {"by": event.by})
                self._set_mode(Mode.OFF, event.by, pressed=True)
            case Press.ALERTS_ON if s.hold_until is not None:
                self._record("alerts_on", params={"by": event.by})
                s.car_hold_until = None
                self._hold_ends()
            case Press.SOUND_AGAIN if self._can_sound():
                self._sound_again(event.by)
            case Press.HAND_SIREN:
                self._hand_siren(event)
            case Press.STOP_HAND_SIREN:
                hand = [area for area in s.sirens if area and event.area in (None, area)]
                if hand:
                    self._sirens_end(hand, timed_out=False)
                    self._record("stop_hand_siren", area=hand[0], params={"by": event.by})

    def _its_me(self, by: str) -> None:
        s = self._s
        inner = s.inner
        if inner is None or inner.level is Level.CHECKING:
            return
        if inner.level is Level.BREAK_IN:  # The code was right, but a moment too late.
            self._stop(by)
        elif s.mode is Mode.AWAY or (
            inner.level is not Level.WARNING and (inner.door or inner.arrived)
        ):
            night = s.mode is Mode.NIGHT
            self._record("welcome", inner.level, inner.area, inner.incident, {"by": by})
            self._set_mode(Mode.OFF, by, pressed=True)
            if inner.door and night:  # They may have been on their way out.
                s.out[inner.device] = Out(s.now)
        else:
            self._record("its_me", inner.level, inner.area, inner.incident, {"by": by})
            s.loose = {}
            if inner.door:  # The same here.
                s.out[inner.device] = Out(s.now)
            self._end_inner(clear=True)
            self._let_off()

    def _stop(self, by: str) -> None:
        s = self._s
        inner = s.inner
        params = {"by": by}
        sounding = bool(s.sirens)
        self._do(SirenOff())
        s.sirens = {}
        if inner is not None and inner.level is Level.BREAK_IN:
            inner.level = Level.CHECKING
            inner.ends = s.now + CHECKING_SECONDS
            inner.shot = None
            self._record("stop", Level.CHECKING, inner.area, inner.incident, params)
        elif sounding:
            self._record("stop", params=params)

    def _can_sound(self) -> bool:
        inner = self._s.inner
        if inner is None or not self._config.sounders:
            return False
        return inner.more or inner.level in (Level.BREAK_IN, Level.CHECKING)

    def _sound_again(self, by: str) -> None:
        s = self._s
        inner = s.inner
        inner.level = Level.BREAK_IN
        inner.ends = None
        inner.more = False
        s.last_seen = s.now
        until = s.now + self._config.siren_seconds
        s.sirens[BREAK_IN_SIRENS] = Siren(s.now, until)
        self._do(SirenOn(None, until))
        self._record("sound_again", Level.BREAK_IN, inner.area, inner.incident, {"by": by})

    def _hand_siren(self, event: Pressed) -> None:
        s = self._s
        area = self._areas.get(event.area)
        if area is None or not area.hand_siren:
            return
        until = s.now + HAND_SIREN_SECONDS
        s.sirens[area.id] = Siren(s.now, until)
        self._do(SirenOn(area.id, until))
        self._record("hand_siren", area=area.id, params={"by": event.by})

    # ---------- Devices, restarts and new settings ----------

    def _usable(self, device: str) -> bool:
        return device not in self._s.failed or device in self._s.failed_before

    def _device(self, event: Device) -> None:
        s = self._s
        params = {"name": event.name}
        known = event.device in s.failed
        if event.device in s.failed_before:
            s.failed_before.remove(event.device)
        if event.ok:
            if known:
                del s.failed[event.device]
                self._record("fault_over", area=event.area, params=params)
            return
        s.failed[event.device] = event.area
        self._forget(event.device)
        if not known:
            self._record("fault", area=event.area, params=params)
            self._tell("fault", Level.QUIET, event.area, **params)

    def _forget(self, device: str) -> None:
        """What it last said no longer counts."""
        s = self._s
        for area, devices in s.seen.items():
            if device in devices:
                self._drop_seen(area, [device], s.now)
        for doors in s.open.values():
            if device in doors:
                doors.remove(device)
        if device in s.upstairs:
            s.upstairs.remove(device)
        s.signs.pop(device, None)
        if s.inner is not None and device in s.inner.seen:
            s.inner.seen.remove(device)

    def _keep_only(self, devices: set[str], doors: dict[str, set[str]]) -> None:
        """Forget everything about devices that were taken out of the settings."""
        s = self._s
        s.open = {
            area: [device for device in found if device in doors.get(area, ())]
            for area, found in s.open.items()
        }
        s.recheck = [device for device in s.recheck if device in devices]
        s.failed = {device: area for device, area in s.failed.items() if device in devices}
        s.failed_before = [device for device in s.failed_before if device in devices]
        s.signs = {device: sign for device, sign in s.signs.items() if device in devices}
        s.out = {device: out for device, out in s.out.items() if device in devices}
        s.loose = {device: loose for device, loose in s.loose.items() if device in devices}
        if s.inner is not None:
            s.inner.seen = [device for device in s.inner.seen if device in devices]

    def _drop_seen(self, area: str, devices: list[str], now: float) -> None:
        s = self._s
        track = s.tracks.get(area)
        if track is not None:
            track.count = self._count(area, now)
            track.at = now
        for device in devices:
            del s.seen[area][device]
        if track is not None:
            self._gone_quiet(area, track)

    def _forget_seen(self, now: float) -> None:
        """Nothing is known to be seen any more, until a device says so again."""
        s = self._s
        for area, devices in s.seen.items():
            if devices:
                self._drop_seen(area, list(devices), now)
        s.upstairs = []

    def _restart(self, now: float) -> None:
        s = self._s
        self._started = True
        inner = s.inner
        counting = self._counting()
        # Its time may have run out as everything stopped, before that was saved.
        maybe = counting and inner.ends <= now
        if s.sirens or maybe or self._unreadable:
            self._do(SirenOff())
            self._record("restarted", self._level())
            s.sirens = {}
        self._forget_seen(s.now)  # As it was when everything stopped.
        s.now = now
        s.failed_before = list(s.failed)
        s.recheck = [device for doors in s.open.values() for device in doors]
        s.inside_since = now
        s.watch_from = now + AWAY_WAIT
        s.leaving_until = None
        if s.mode is Mode.AWAY and s.inside != "off":
            s.inside = "waiting"
        if inner is not None:
            inner.shot = None
        if counting:
            inner.level = Level.URGENT
            inner.ends = now + ONE_SIGN_SECONDS
            self._tell("restarted_during", Level.URGENT, inner.area, inner.incident, urgent=True)
            self._record("restarted_during", Level.URGENT, inner.area, inner.incident)
        self._fit()

    def _use(self, config: Config) -> None:
        self._config = config
        self._areas = {area.id: area for area in config.areas}

    def _fit(self) -> None:
        """Let go of areas that are no longer there or no longer watched."""
        s = self._s
        for area in list(s.tracks):
            known = self._areas.get(area)
            if known is None or known.kind is Kind.INSIDE or not self._watched(known):
                self._end_track(area)
        for area in list(s.cars):
            if area not in self._areas:
                self._car_over(area)
        gone = [a for a in s.sirens if a and not (a in self._areas and self._areas[a].hand_siren)]
        if gone:
            self._sirens_end(gone, timed_out=False)
        s.seen = {area: devices for area, devices in s.seen.items() if area in self._areas}
        s.open = {area: doors for area, doors in s.open.items() if area in self._areas}
        s.changed = {area: when for area, when in s.changed.items() if area in self._areas}
        s.lights = {area: when for area, when in s.lights.items() if area in self._areas}
        s.car_away = [area for area in s.car_away if area in self._areas]
        s.failed = {d: area for d, area in s.failed.items() if area is None or area in self._areas}
        if s.inside == "off":
            s.watch_from = s.now
        self._fit_inside()

    def _fit_inside(self) -> None:
        """Whether inside can be watched at all."""
        s = self._s
        if not self._inside_areas():
            s.inside = "off"
        elif s.mode is Mode.NIGHT and not self._config.has_upstairs:
            s.inside = "doors"  # Nothing can tell a resident from a burglar.
        elif s.inside in ("off", "doors"):
            s.inside = "waiting"
            s.inside_since = s.now

    # ---------- Small helpers ----------

    def _watched(self, area: Area) -> bool:
        return self._s.mode is not Mode.OFF and self._s.mode in area.modes

    def _inside_areas(self) -> list[Area]:
        return [a for a in self._config.areas if a.kind is Kind.INSIDE and self._watched(a)]

    def _level(self) -> Level:
        s = self._s
        levels = [Level.QUIET, *(self._track_level(track) for track in s.tracks.values())]
        if s.cars:
            levels.append(Level.URGENT)
        if s.inner is not None:
            levels.append(s.inner.level)
        return max(levels, key=LEVELS.index)

    def _new_incident(self) -> str:
        self._s.number += 1
        return f"{int(self._s.now)}-{self._s.number}"

    def _do(self, action: Action) -> None:
        self._out.append(action)

    def _clear(self, incident: str) -> None:
        self._do(Clear(incident))
        if incident in self._s.showing:
            self._s.showing.remove(incident)

    def _only_record(self, key: str, area: str, device: str) -> None:
        incident = self._new_incident()
        self._do(Snapshot(area, incident))
        self._record(key, area=area, incident=incident, params={"device": device})

    def _record(
        self,
        key: str,
        level: Level = Level.QUIET,
        area: str | None = None,
        incident: str | None = None,
        params: dict[str, Any] | None = None,
        practice: bool = False,
    ) -> None:
        self._do(Record(key, level, area, incident, params or {}, practice))
        if incident is not None:
            log = self._s.log.setdefault(incident, [])
            log.append({"at": self._s.now, "key": key, "area": area})
            del log[:-30]

    def _tell(
        self,
        key: str,
        level: Level,
        area: str | None,
        incident: str | None = None,
        *,
        urgent: bool = False,
        speak: bool = False,
        backup: bool = False,
        buttons: tuple[Press, ...] = (),
        **params: Any,
    ) -> None:
        s = self._s
        self._do(
            Tell(
                key,
                level,
                s.mode,
                incident,
                area,
                params,
                urgent=urgent,
                speak=speak,
                backup=backup,
                buttons=buttons,
            )
        )
        if incident is not None and incident not in s.showing:
            s.showing = [*s.showing[-19:], incident]

    def _view_incident(self, now: float) -> dict[str, Any] | None:
        s = self._s
        tracks = [area for area in s.tracks if area in self._areas]
        count = first = second = None
        if s.inner is not None:
            incident, started = s.inner.incident, s.inner.started
            area, device = s.inner.area, s.inner.device
        elif s.cars:
            area = max(s.cars, key=s.cars.get)
            incident, started = s.car_incidents[area], s.cars[area]
            device = next(iter(s.open.get(area, [])), None)
        elif tracks:
            area = max(tracks, key=lambda a: (s.tracks[a].fired, self._count(a, now)))
            incident, started = s.outside, s.tracks[area].started
            device = next(iter(s.seen.get(area, {})), None)
            count = self._count(area, now)
            first, second = self._areas[area].first, self._areas[area].second
        else:
            return None
        return {
            "id": incident,
            "area": area,
            "device": device,
            "started": started,
            "count": count,
            "first": first,
            "second": second,
            "can_sound": self._can_sound(),
            "times": list(s.log.get(incident, [])),
        }

    def _view_area(self, area: Area) -> dict[str, Any]:
        s = self._s
        if area.id in s.car_away:
            state = "away"
        elif s.open.get(area.id):
            state = "open"
        elif s.seen.get(area.id):
            state = "moving" if area.kind is Kind.INSIDE else "seen"
        elif area.id in s.failed.values():
            state = "fault"
        else:
            state = "quiet"
        return {
            "id": area.id,
            "name": area.name,
            "kind": str(area.kind),
            "watched": self._watched(area),
            "state": state,
            "at": s.changed.get(area.id),
            "hand_siren": area.hand_siren,
        }
