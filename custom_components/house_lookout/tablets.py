"""Wall tablets: their screens, their chargers, and cameras that come up by themselves.

None of this needs Lookout's areas to be set up, and nothing here can raise or quieten an alarm.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from homeassistant.core import State, callback

from .engine.types import Level
from .settings import Links, answering, ref_key, ref_name

if TYPE_CHECKING:
    from .lookout import Lookout

_AGAIN = 60  # Seconds before asking a switch a second time.
_SILENT = 600  # A tablet whose battery says nothing for this long may be flat.
_RESCUE = 4 * 3600  # How long to charge one of those.
_CALM = (Level.QUIET, Level.SEEN)


def battery_level(state: State | None) -> float | None:
    """How full a battery is, if it says."""
    try:
        level = float(state.state) if state else None
    except ValueError:
        return None
    return level if level is not None and 0 <= level <= 100 else None


def warn_level(tablet: dict[str, Any]) -> int:
    """When to warn of a low battery, or 0 for never.

    With a charger it's only worth hearing about when charging hasn't helped.
    """
    if tablet["charger"] and tablet["warn"]:
        return max(1, min(tablet["warn"], tablet["charge_from"] - 5))
    return tablet["warn"]


class Tablets:
    """Looks after the wall tablets."""

    def __init__(self, lookout: Lookout) -> None:
        """Prepare."""
        self._lookout = lookout
        self._hass = lookout.hass
        self._links: Links | None = None
        self._was: dict[str, str | None] = {}
        self._used: dict[str, float] = {}  # When each tablet last had a reason to be on.
        self._asked: dict[str, tuple[bool, float]] = {}
        self._silent: dict[str, float] = {}
        self._showing: dict[str, Any] | None = None
        self._shown = 0
        self._timer: asyncio.TimerHandle | None = None

    @property
    def _tablets(self) -> list[dict[str, Any]]:
        return self._lookout.settings["tablets"]

    # ---------- Starting and stopping ----------

    @callback
    def start(self) -> None:
        """Follow what was chosen. Call again after the settings change."""
        if self._links:
            self._links.stop()
        settings = self._lookout.settings
        refs = [ref for tablet in self._tablets for ref in tablet["wake"]]
        refs += [tablet["screen"] for tablet in self._tablets if tablet["screen"]]
        refs += [show["when"] for show in settings["shows"]]
        self._links = Links(self._hass, refs, self._said)
        self._links.start()
        self._was = {}
        for ref in refs:
            state = self._links.state(ref_key(ref))
            self._was[ref_key(ref)] = state.state if state else None
        now = self._lookout.now()
        ids = {tablet["id"] for tablet in self._tablets}
        self._used = {each: self._used.get(each, now) for each in ids}
        self._silent = {each: at for each, at in self._silent.items() if each in ids}

    @callback
    def stop(self) -> None:
        """Stop."""
        if self._links:
            self._links.stop()
            self._links = None
        if self._timer:
            self._timer.cancel()
        self._timer = self._showing = None

    # ---------- What happens ----------

    @callback
    def _said(self, key: str, state: State | None) -> None:
        was, self._was[key] = self._was.get(key), state.state if state else None
        if state is None or not answering(state) or state.state == was:
            return
        if state.domain == "event":
            # A time that comes back after a restart isn't news. The first ever, from "unknown", is.
            kinds = state.attributes.get("event_types") or ()
            kind = state.attributes.get("event_type")
            happened = was not in (None, "unavailable") and ("ring" not in kinds or kind == "ring")
        else:
            happened = state.state == "on" and was == "off"
        if not happened:
            return
        now = self._lookout.now()
        for tablet in self._tablets:
            if tablet["screen"] and ref_key(tablet["screen"]) == key:
                self._used[tablet["id"]] = now
            elif key in [ref_key(ref) for ref in tablet["wake"]]:
                self._wake(tablet, now)
        for show in self._lookout.settings["shows"]:
            if ref_key(show["when"]) == key:
                self._show(show, now)

    def _wake(self, tablet: dict[str, Any], now: float) -> None:
        self._used[tablet["id"]] = now
        state = self._state(tablet["screen"])
        if state is None or state.state != "on":
            self._lookout.actor.turn_screen(tablet, True)

    @callback
    def touched(self, user: Any) -> None:
        """Someone is using a tablet, so leave its screen on."""
        for tablet in self._tablets:
            if tablet["user_id"] == user.id:
                self._used[tablet["id"]] = self._lookout.now()

    def wants_touches(self, user: Any) -> bool:
        """Whether a tablet's page should say when it's touched."""
        return any(each["screen_off"] and each["user_id"] == user.id for each in self._tablets)

    # ---------- Cameras that come up ----------

    def _show(self, show: dict[str, Any], now: float) -> None:
        camera = self._lookout.resolve(show["camera"])
        if camera is None or not self._tablets:
            return
        seconds = show["seconds"]
        if self._showing and self._showing["camera"] == camera:
            # Movement just after the doorbell mustn't cut short what the doorbell asked for.
            seconds = max(seconds, self._showing["until"] - now)
        self._shown += 1
        self._showing = {
            "id": f"{int(now)}-{self._shown}",
            "camera": camera,
            "title": show["name"] or ref_name(self._hass, show["when"]),
            "until": now + seconds,
        }
        if self._timer:
            self._timer.cancel()
        self._timer = self._hass.loop.call_later(seconds, self._shown_enough)
        for tablet in self._tablets:
            self._wake(tablet, now)
        self._lookout.async_show()

    @callback
    def _shown_enough(self) -> None:
        self._timer = self._showing = None
        self._lookout.async_show()

    def showing(self) -> dict[str, Any] | None:
        """The camera to show on tablets now."""
        return self._showing

    # ---------- Every few seconds ----------

    @callback
    def check(self, now: float) -> None:
        """Charge batteries, and turn off screens nobody is using."""
        for tablet in self._tablets:
            self._check_charger(tablet, now)
            self._check_screen(tablet, now)

    def _state(self, ref: dict[str, Any] | None) -> State | None:
        entity_id = ref and self._lookout.resolve(ref)
        return self._hass.states.get(entity_id) if entity_id else None

    def _due(self, key: str, on: bool, now: float) -> bool:
        """Whether to ask now. A switch that takes a while isn't asked over and over."""
        before = self._asked.get(key)
        if before and before[0] == on and 0 <= now - before[1] < _AGAIN:
            return False
        self._asked[key] = (on, now)
        return True

    def _check_charger(self, tablet: dict[str, Any], now: float) -> None:
        if not tablet["charger"] or not tablet["battery"]:
            return
        level = battery_level(self._state(tablet["battery"]))
        wanted = None
        if level is not None:
            self._silent.pop(tablet["id"], None)
            if level <= tablet["charge_from"]:
                wanted = True
            elif level >= tablet["charge_to"]:
                wanted = False
        else:
            silent = now - self._silent.setdefault(tablet["id"], now)
            if _SILENT <= silent < _RESCUE:
                wanted = True
            elif _RESCUE <= silent < _RESCUE + _SILENT:
                wanted = False  # It has had long enough. After this, leave the plug alone.
        plug = self._state(tablet["charger"])
        if wanted is None or plug is None or plug.state not in ("on", "off"):
            return
        if (plug.state == "on") != wanted and self._due(f"charger:{tablet['id']}", wanted, now):
            self._lookout.actor.turn_charger(tablet, wanted)

    def _check_screen(self, tablet: dict[str, Any], now: float) -> None:
        if not tablet["screen_off"] or not tablet["screen"]:
            return
        key = tablet["id"]
        moving = any((state := self._state(ref)) and state.state == "on" for ref in tablet["wake"])
        if moving or self._showing or Level(self._lookout.view()["level"]) not in _CALM:
            self._used[key] = now
            return
        used = self._used.get(key, now)
        if now < used:  # The clock was put back.
            self._used[key] = used = now
        state = self._state(tablet["screen"])
        if state is None or state.state != "on" or now - used < tablet["screen_off"] * 60:
            return
        if self._due(f"screen:{key}", False, now):
            self._lookout.actor.turn_screen(tablet, False)
