"""What Lookout does by itself: Night on time, Away when everyone is out, and reminders."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .engine.types import Kind, Level, Mode, Record, Tell
from .settings import Startup, answering, ref_key
from .tablets import battery_level, warn_level

if TYPE_CHECKING:
    from .lookout import Lookout

_JUST_CHANGED = 300  # Night doesn't follow this soon after someone turned Lookout off.
_CHARGED = 30  # Per cent above the warning, before there can be another.


def in_window(start: str, end: str, now: float, zone: tzinfo) -> bool:
    """Whether it is between two times of day, over midnight if need be.

    Works from the last time each came round, not from what the clock shows, so an hour that
    comes twice in autumn doesn't turn anything on and off again.
    """
    today = datetime.fromtimestamp(now, zone).date()

    def last(at: str) -> float:
        def on(day: date) -> float:
            return datetime.combine(day, time.fromisoformat(at), zone).timestamp()

        return max(when for back in range(3) if (when := on(today - timedelta(back))) <= now)

    return last(start) > last(end)


class Routine:
    """Watches the clock and who is home. saved is kept over restarts."""

    def __init__(self, lookout: Lookout) -> None:
        """Prepare."""
        self._lookout = lookout
        self._hass = lookout.hass
        self._startup = Startup(lookout.hass)
        self._mode_at = 0.0
        self.saved: dict[str, Any] = {}

    @callback
    def start(self, saved: dict[str, Any]) -> None:
        """Carry on from before a restart."""
        self.saved = saved
        self._startup.start()
        # With nothing remembered, a night that has begun must still be guarded.
        saved.setdefault("night", False)
        saved.setdefault("night_on", self._choice())

    @callback
    def stop(self) -> None:
        """Stop."""
        self._startup.stop()

    @callback
    def new_settings(self) -> None:
        """A new choice for Night counts from its next beginning, not from now."""
        if self.saved.get("night_on") != self._choice():
            self.saved["night_on"] = self._choice()
            self.saved["night"] = self._night_wanted(self._lookout.now())

    @callback
    def check(self, now: float) -> None:
        """Do what is due. Called every few seconds."""
        if not self._lookout.settings["finished"]:
            return
        self._check_night(now)
        self._check_practice(now)
        self._check_batteries()

    # ---------- Night ----------

    def _choice(self) -> list[Any]:
        chosen = self._lookout.settings["night_on"]
        follow = chosen["follow"] and ref_key(chosen["follow"])
        return [chosen["how"], chosen["from"], chosen["to"], follow, chosen["follow_state"]]

    def _night_wanted(self, now: float) -> bool | None:
        """Whether Night should be on, or None when that isn't known or isn't ours to say."""
        chosen = self._lookout.settings["night_on"]
        if chosen["how"] == "time":
            return in_window(chosen["from"], chosen["to"], now, dt_util.get_default_time_zone())
        if chosen["how"] != "follow" or not chosen["follow"] or self._startup.settling(now):
            return None
        entity_id = self._lookout.resolve(chosen["follow"])
        state = self._hass.states.get(entity_id) if entity_id else None
        if not answering(state):
            return None
        return state.state.casefold() == chosen["follow_state"].strip().casefold()

    def tablet_night(self, now: float) -> bool:
        """Whether Lookout is the main page on wall tablets. It never turns Night on."""
        if self._lookout.mode is Mode.NIGHT:
            return True
        chosen = self._lookout.settings["tablet_night"]
        return chosen["how"] == "time" and in_window(
            chosen["from"], chosen["to"], now, dt_util.get_default_time_zone()
        )

    def _check_night(self, now: float) -> None:
        wanted = self._night_wanted(now)
        if wanted is None or wanted == self.saved["night"]:
            return
        if self.saved["night"] is None:
            self.saved["night"] = wanted
            return
        mode = self._lookout.mode
        if wanted:
            # While everyone is away it waits, so Night begins once they are back.
            if mode is Mode.AWAY or now - self._mode_at < _JUST_CHANGED:
                return
            self._lookout.set_mode(Mode.NIGHT, automatic=True)
        elif mode is Mode.NIGHT:
            then = Mode.AWAY if self._left_at_night() else Mode.OFF
            self._lookout.set_mode(then, automatic=True)
            if self._lookout.mode is Mode.NIGHT:
                return  # The rules won't during an alarm. Try again later.
            away_on = self._lookout.settings["away_on"]
            if then is Mode.OFF and self.saved.get("out") and away_on != "hand":
                self._lookout.tell(self._quiet("everyone_out"))
        self.saved["night"] = wanted

    def _left_at_night(self) -> bool:
        """Whether everyone went out while Night was on, and nothing has moved indoors since."""
        out_at = self.saved.get("out_at")
        return bool(
            self._lookout.settings["away_on"] == "auto"
            and self.saved.get("out")
            and out_at
            and self._lookout.view()["moved"] < out_at
        )

    @callback
    def mode_changed(self, mode: Mode, now: float) -> None:
        """Hear of every change of mode."""
        self._mode_at = now
        if mode is Mode.AWAY and self.saved.get("night"):
            self.saved["night"] = False
        if mode is Mode.NIGHT and self._lookout.settings["car_reminder"]:
            self._remind_of_cars()

    def _remind_of_cars(self) -> None:
        away = {area["id"] for area in self._lookout.view()["areas"] if area["state"] == "away"}
        for area in self._lookout.settings["areas"]:
            if area["kind"] != Kind.CAR or area["id"] in away:
                continue
            for ref in area["opens"]:
                entity_id = self._lookout.resolve(ref) or ""
                state = self._hass.states.get(entity_id)
                if entity_id.startswith("lock.") and state and state.state in ("unlocked", "open"):
                    self._tell("car_unlocked", area["id"])
                    break

    # ---------- Who is home ----------

    @callback
    def everyone_out(self, out: bool) -> None:
        """Everyone has been out for a while, or someone is back."""
        # Once for each time they go out. A restart says it again.
        if not out or self.saved.get("out"):
            return
        self.saved |= {"out": True, "out_at": self._lookout.now()}
        self._record("everyone_out")
        how = self._lookout.settings["away_on"]
        if self._lookout.mode is Mode.AWAY or how == "hand":
            return
        if how == "auto" and self._lookout.mode is Mode.NIGHT:
            return  # A phone can lose its place at night, and Away has no patience with whoever is up.
        if how == "auto":
            self._lookout.set_mode(Mode.AWAY, automatic=True)
        else:
            self._lookout.tell(self._quiet("everyone_out"))

    @callback
    def people_changed(self, people: list[dict[str, Any]]) -> None:
        """Hear of every change in who is home."""
        if any(person["home"] for person in people):
            self.saved["out"] = False

    @callback
    def arrived(self, who: str) -> None:
        """Someone, or a car, has come home."""
        if who not in [person["name"] for person in self._lookout.settings["people"]]:
            self._record("arrived")
            return
        self._record("welcome_home", who=who)
        if self._lookout.mode is not Mode.OFF:
            # Only aloud when nobody is there to be woken.
            speak = self._lookout.mode is Mode.AWAY
            self._lookout.tell(self._quiet("welcome_home", speak=speak, who=who))

    # ---------- Practice and batteries ----------

    def _check_practice(self, now: float) -> None:
        practice = self._lookout.settings["practice"]
        until = practice["until"]
        if not practice["on"] or not until or now < until or self.saved.get("practice") == until:
            return
        self.saved["practice"] = until
        if self._lookout.settings["sirens"]:
            self._tell("practice_over")
        else:
            self._record("practice_over")

    def _check_batteries(self) -> None:
        told = self.saved.setdefault("low", [])
        tablets = self._lookout.settings["tablets"]
        told[:] = [each for each in told if each in [tablet["id"] for tablet in tablets]]
        for tablet in tablets:
            entity_id = tablet["battery"] and self._lookout.resolve(tablet["battery"])
            state = self._hass.states.get(entity_id) if entity_id else None
            left, low = battery_level(state), warn_level(tablet)
            if left is None:
                continue
            if low and left <= low and tablet["id"] not in told:
                told.append(tablet["id"])
                self._tell("low_battery", name=tablet["name"])
            elif left >= low + _CHARGED and tablet["id"] in told:
                told.remove(tablet["id"])

    # ---------- Saying it ----------

    def _quiet(self, key: str, area: str | None = None, speak: bool = False, **params: Any) -> Tell:
        return Tell(key, Level.QUIET, self._lookout.mode, None, area, params, speak=speak)

    def _tell(self, key: str, area: str | None = None, **params: Any) -> None:
        self._lookout.tell(self._quiet(key, area, **params))
        self._record(key, area, **params)

    def _record(self, key: str, area: str | None = None, **params: Any) -> None:
        self._lookout.record(Record(key, Level.QUIET, area, None, params))
