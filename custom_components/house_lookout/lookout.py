"""Joins the parts of security: devices, rules, sirens, phones, history and pages.

Everything that happens goes through handle(). The rules answer with actions, which are
carried out in order once what the rules remember has been saved.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from . import issues, view, wording
from .act import Actor, as_area
from .code import Code, CodeWait, async_forget_code
from .const import DOMAIN
from .engine import Engine
from .engine.types import (
    Action,
    Arrived,
    Clear,
    Config,
    Device,
    Event,
    Kind,
    Level,
    Mode,
    ModeIs,
    Press,
    Pressed,
    Quieten,
    Record,
    SetMode,
    SirenOff,
    SirenOn,
    Snapshot,
    Step,
    Tell,
)
from .history import History, async_forget_history
from .layout import resolve_ref
from .notify import Phones
from .presence import Presence
from .routine import Routine
from .settings import (
    TABLET_USES,
    Ref,
    Settings,
    SettingsStore,
    async_forget_settings,
    blank_settings,
    links,
    ref_key,
    to_config,
)
from .story import Story
from .tablets import Tablets
from .watch import Watch

_LOGGER = logging.getLogger(__name__)
_SAVE = 0.5  # The sirens' own list waits for the disk too, so together it stays near 2 seconds.
_SAVE_LATER = 10
_ROUTINE = timedelta(seconds=15)
_PAGES = 0.5  # At most twice a second.
_FAULTS = 10  # Seconds. Long enough for everything on one hub to be noticed.
_DOORS = (
    "entry",
    "door_no_code",
    "keeps_opening",
    "stands_open",
    "warning",
    "left_open",
    "went_out",
    "came_back",
    "opened",
)
_LINES = 200
_ALERTING = (Level.ENTRY, Level.WARNING, Level.BREAK_IN, Level.CHECKING)

LOOKOUT: HassKey[Lookout] = HassKey(f"{DOMAIN}_lookout")


class Refused(HomeAssistantError):
    """Something a person asked for can't be done. code is for pages, the text for people."""

    def __init__(self, code: str, text: str) -> None:
        """Say why."""
        self.code = code
        super().__init__(text)


class Lookout:
    """Security for one home."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare. Nothing is read or followed yet."""
        self.hass = hass
        self.store = SettingsStore(hass)
        self.code = Code(hass)
        self.history = History(hass, self.settings["history_days"])
        self.actor = Actor(hass, self.settings, self.resolve, self._problem, self.now)
        self.phones = Phones(
            hass,
            self.settings,
            self.resolve,
            self._problem,
            self._phone_pressed,
            self._picture,
            self.now,
        )
        self.story = Story(self.history, self.cameras)
        self.engine = Engine(Config(), None, self.now())
        self.routine = Routine(self)
        self.tablets = Tablets(self)
        self.memo: dict[str, Any] = {}  # Small things to remember over a restart.
        self.failed: dict[str, dict[str, Any]] = {}  # Devices that stopped answering.
        self.lines: dict[tuple[str, str, str | None], str] = {}  # Said about incidents now.
        self.persons: dict[str, bool] = {}  # Whether it was a person last seen in an area.
        self.missing = issues.Missing(hass)
        self._followed: Any = None
        self._follow_devices()
        self._memory = _memory_store(hass)
        self._running = False
        self._problems: dict[str, dict[str, Any]] = {}
        self._tested: list[dict[str, Any]] = []
        self._testing = False
        self._trusted: tuple[str, set[str]] = ("", set())  # Who stopped which incident's sirens.
        self._stops: list[CALLBACK_TYPE] = []
        self._tasks: set[asyncio.Task[Any]] = set()
        self._waiting: deque[list[Action]] = deque()
        self._saver: asyncio.Task[None] | None = None
        self._save_due = False
        self._timer: asyncio.TimerHandle | None = None
        self._new_faults: dict[str, Tell] = {}
        self._fault_timer: asyncio.TimerHandle | None = None
        self._early: list[tuple[Tell, wording.Words]] = []  # Before the event entity was there.
        self._listeners: list[Callable[[bool], None]] = []
        self._alert_listeners: list[Callable[[Tell, wording.Words], None]] = []
        self._shown: tuple[str, str] = ("", "")  # The mode and level pages were last sent.
        self._shown_at = float("-inf")
        self._show_timer: asyncio.TimerHandle | None = None

    # ---------- Starting and stopping ----------

    async def async_start(self) -> None:
        """Load everything, make sure no siren is left on, then begin."""
        self._stops.append(
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._home_assistant_stops)
        )
        await self.store.async_start()
        self._use_settings()
        self._follow_devices()  # Now that it's known what to follow.
        await self.actor.async_recover()
        await self.code.async_load()
        await self.history.async_start()
        memory = await self._async_load_memory()
        now = self.now()
        self.story.start(now)
        actions = self._start_engine(memory, now)
        self.routine.start(self.memo.setdefault("routine", {}))
        self._running = True
        self.phones.async_start()
        self._carry_out(actions, True)
        self._start_following()
        self.tablets.start()
        if self.mode is not Mode.OFF and not self.settings["finished"]:
            self.set_mode(Mode.OFF)
        self._stops.append(async_track_time_interval(self.hass, self._every_so_often, _ROUTINE))
        if self.code_lost and self.settings["finished"]:
            self.tell(Tell("code_lost", Level.QUIET, self.mode))
        await issues.async_refresh(self)

    async def async_stop(self) -> None:
        """Stop everything, turn the sirens off and save."""
        was, self._running = self._running, False
        while self._stops:
            self._stops.pop()()
        self.watch.stop()
        self.presence.stop()
        self.routine.stop()
        self.tablets.stop()
        self.phones.async_stop()
        for timer in (self._timer, self._show_timer, self._fault_timer):
            if timer:
                timer.cancel()
        self._timer = self._show_timer = self._fault_timer = None
        for listener in tuple(self._listeners):
            listener(True)
        self._listeners.clear()
        for task in tuple(self._tasks):
            task.cancel()
        if self._saver:
            self._saver.cancel()
        self._act()
        await self.actor.async_stop()
        await self.phones.async_finish()
        if was:  # Otherwise nothing was loaded, and saving would lose it.
            await self.history.async_stop()
            await self._memory.async_save(self._remembered())
            await self.store.async_stop()

    async def _home_assistant_stops(self, _event: Any) -> None:
        # This listener is the one running, and Home Assistant is about to drop them all.
        await self.async_stop()

    def now(self) -> float:
        """The time, in seconds."""
        return dt_util.utcnow().timestamp()

    # ---------- Settings ----------

    @property
    def settings(self) -> Settings:
        """The settings now."""
        return self.store.settings

    @property
    def _guarded(self) -> Settings:
        """What is watched. Nothing is until setup is finished."""
        return self.settings if self.settings["finished"] else blank_settings()

    def _config(self, now: float) -> Config:
        return to_config(self.hass, self._guarded, now)

    def _use_settings(self) -> None:
        self.actor.update(self.settings)
        self.phones.update(self.settings)
        self.history.set_days(self.settings["history_days"])

    async def async_new_settings(self) -> None:
        """Use settings that were just saved. Alarms and sirens carry on."""
        self._use_settings()
        now = self.now()
        same = self._followed == self._to_follow()
        if not same:
            self.watch.stop()
            self.presence.stop()
            self._follow_devices()
        known, doors = self.watch.known(), self.watch.doors()
        self.failed = {device: each for device, each in self.failed.items() if device in known}
        self._new_faults = {d: tell for d, tell in self._new_faults.items() if d in known}
        self._carry_out(self.engine.reconfigure(self._config(now), now, known, doors), True)
        if same:
            self.watch.again()
        else:
            self._start_following()
        self.routine.new_settings()
        self.tablets.start()
        self._changed()
        await issues.async_refresh(self)

    def _to_follow(self) -> list[Any]:
        """Everything Watch and Presence were made from."""
        settings = self._guarded
        uses = ("lights", "speakers", "voice", "script", "ai", "follow", *TABLET_USES)
        return [
            [
                (link.use, link.area and link.area["id"], ref_key(link.ref))
                for link in links(settings)
                if link.use not in uses
            ],
            [(area["id"], area["name"], area["kind"]) for area in settings["areas"]],
            [
                (person["id"], person["name"], [ref_key(ref) for ref in person["refs"]])
                for person in settings["people"]
            ],
        ]

    def _follow_devices(self) -> None:
        self._followed = self._to_follow()
        self.watch = Watch(self.hass, self._guarded, self.handle)
        self.presence = Presence(
            self.hass,
            self._guarded,
            arrived=self._arrived,
            everyone_out=self.routine.everyone_out,
            car_home=self.handle,
            changed=self._people_changed,
        )

    def _start_following(self) -> None:
        self.presence.start()  # First, so a car that is out isn't guarded.
        self.watch.start()

    # ---------- What happens ----------

    @property
    def mode(self) -> Mode:
        """The mode now."""
        return Mode(self.view()["mode"])

    def view(self) -> dict[str, Any]:
        """What the rules say now."""
        return self.engine.view(self.now())

    @callback
    def handle(self, event: Event) -> None:
        """Pass one event to the rules, and do what they say."""
        if not self._running:
            return
        if isinstance(event, Device):
            self._device(event)
        soon = isinstance(event, (SetMode, Pressed, Arrived))
        actions = self.engine.handle(event, self.now())
        if isinstance(event, Device):
            actions = self._gather_faults(event, actions)
        self._carry_out(actions, soon)

    def _gather_faults(self, event: Device, actions: list[Action]) -> list[Action]:
        """Keep alerts about devices back a moment, so ten that stop together are one alert."""
        if event.ok:
            self._new_faults.pop(event.device, None)
        rest = []
        for action in actions:
            if isinstance(action, Tell) and action.key == "fault":
                self._new_faults[event.device] = action
            else:
                rest.append(action)
        if self._new_faults and self._fault_timer is None:
            self._fault_timer = self.hass.loop.call_later(_FAULTS, self._tell_faults)
        return rest

    @callback
    def _tell_faults(self) -> None:
        self._fault_timer = None
        faults, self._new_faults = list(self._new_faults.values()), {}
        if not faults:
            return
        areas = {fault.area for fault in faults}
        names = list(dict.fromkeys(fault.params["name"] for fault in faults))
        params = {"name": names[0]} if len(names) == 1 else {"names": names}
        area = areas.pop() if len(areas) == 1 else None
        self.tell(replace(faults[-1], mode=self.mode, area=area, params=params))

    @callback
    def set_mode(self, mode: Mode, by: str = "", automatic: bool = False) -> None:
        """Change the mode. Whether it's allowed was decided before."""
        if self.mode is Mode.OFF and mode is not Mode.OFF:
            for opened in self.watch.open_unseen():
                self.engine.handle(opened, self.now())  # Off, so there is nothing to do.
        self.handle(SetMode(mode, by, automatic))

    @callback
    def _tick(self) -> None:
        if self._timer:  # This is also called between times, so one may still be set.
            self._timer.cancel()
            self._timer = None
        worked = False
        try:
            self._carry_out(self.engine.tick(self.now()), False)
            worked = True
        finally:
            if not worked:
                self._schedule(1)

    @callback
    def _schedule(self, least: float = 0.0) -> None:
        """Set the one timer for when the rules next have something to do."""
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._running and (wake := self.engine.wake_at()) is not None:
            delay = max(least, wake - self.now())
            self._timer = self.hass.loop.call_later(delay, self._tick)

    @callback
    def _every_so_often(self, _now: datetime) -> None:
        now = self.now()
        if self.code.is_set:
            self.memo["code"] = True  # So that it's missed if its file goes.
        self._tick()  # In case the clock was changed.
        self.routine.check(now)
        self.tablets.check(now)
        if self.missing.check(self.settings, now):
            self._start(issues.async_refresh(self))
        self._changed()

    def _device(self, event: Device) -> None:
        if event.ok:
            self.failed.pop(event.device, None)
        else:
            since = self.failed.get(event.device, {}).get("since", self.now())
            self.failed[event.device] = {"name": event.name, "area": event.area, "since": since}

    @callback
    def _arrived(self, who: str) -> None:
        self.handle(Arrived(who))
        self.routine.arrived(who)

    @callback
    def _people_changed(self) -> None:
        self.routine.people_changed(self.presence.people())
        self._changed()

    @callback
    def _phone_pressed(self, pressed: Pressed, _device_id: str) -> None:
        self.handle(pressed)

    # ---------- Doing ----------

    @callback
    def _carry_out(self, actions: list[Action], soon: bool) -> None:
        """Do these after saving what the rules remember, and after any before them."""
        if actions:
            self._waiting.append([self._named(action) for action in actions])
        soon |= any(isinstance(each, (Tell, Clear, SirenOn, SirenOff, ModeIs)) for each in actions)
        if any(isinstance(each, SirenOff) for each in actions):
            self._act()  # Silence waits for nothing.
            self._write()
        elif self._saver and not self._saver.done():
            pass  # It does these too, in their turn.
        elif soon:
            self._saver = self.hass.async_create_background_task(
                self._save_then_act(), f"{DOMAIN} save"
            )
        else:
            self._act()
            self._write_later()
        self._schedule()
        self._changed()

    async def _save_then_act(self) -> None:
        while True:
            count = len(self._waiting)
            await asyncio.wait({self._write()}, timeout=_SAVE)
            self._act(count)
            if not self._waiting:
                return

    @callback
    def _act(self, count: int | None = None) -> None:
        for _ in range(len(self._waiting) if count is None else count):
            if not self._waiting:
                return
            actions = self._waiting.popleft()
            for action in actions:  # Neither of these waits or raises.
                self.actor.do(action)
                self.phones.do(action)
            try:
                self._tell_the_rest(actions)
            except Exception:
                _LOGGER.exception("The history or a page couldn't be told what happened")

    def _tell_the_rest(self, actions: list[Action]) -> None:
        now = self.now()
        for action in actions:  # First, so there is an event for the pictures to go to.
            if isinstance(action, Record):
                self.record(action)
        incidents = {}
        for action in actions:
            match action:
                case Snapshot():
                    incidents[action.area] = action.incident
                    self.story.snapshot(action)
                case Step(step="seen"):
                    self._look(action.area, incidents.get(action.area))
                case Step(step="over"):
                    self.story.over(action.area, now)
                case ModeIs():
                    self.memo |= {"alerts": 0, "alerted": None}
                    self._problems.pop("memory", None)
                    self.routine.mode_changed(action.mode, now)
                case Tell():
                    self._alerted(action)

    def _named(self, action: Action) -> Action:
        """Swap devices for the names people know."""
        if not isinstance(action, (Tell, Record)):
            return action
        try:
            return self._with_names(action)
        except Exception:
            _LOGGER.exception("A name couldn't be found, so an alert goes out without it")
            return action

    def _with_names(self, action: Tell | Record) -> Action:
        params = dict(action.params)
        doors = action.key in _DOORS
        if device := params.pop("device", None):
            name = self.door_name(action.area, device) if doors else self.watch.name(device)
            params.setdefault("name", name)
        if devices := params.pop("devices", None):
            params["names"] = [self.door_name(action.area, each) for each in devices]
        if action.key == "seen" and "person" not in params:
            params["person"] = self.watch.sees(action.area) is not False
        if action.area and "person" in params:
            self.persons[action.area] = params["person"]
        if isinstance(action, Tell) and action.incident:
            if look := self.memo.get("looks", {}).get(f"{action.incident} {action.area}"):
                params["look"] = look
        return replace(action, params=params)

    def door_name(self, area_id: str | None, device: str | None) -> str:
        """What people call a door: the area, unless it has several."""
        area = self._area(area_id)
        if area and area["kind"] == Kind.WAY_IN and len(area["opens"]) == 1:
            return area["name"]
        return self.watch.name(device) if device else ""

    @callback
    def tell(self, tell: Tell) -> None:
        """Tell people something the rules know nothing about."""
        self._waiting.append([tell])
        if not self._saver or self._saver.done():
            self._act()
        self._write_later()

    @callback
    def record(self, record: Record) -> None:
        """Put a line in the history."""
        text = wording.history(record.key, record.params, as_area(self._area(record.area)))
        if record.incident:
            self.lines[record.incident, record.key, record.area] = text
            while len(self.lines) > _LINES:
                del self.lines[next(iter(self.lines))]
        self.story.record(record, text, self.now())

    def _alerted(self, tell: Tell) -> None:
        if tell.level is not Level.QUIET and tell.incident != self.memo.get("alerted"):
            self.memo["alerted"] = tell.incident
            self.memo["alerts"] = self.memo.get("alerts", 0) + 1
        words = wording.message(tell.key, tell.params, as_area(self._area(tell.area)))
        if not self._alert_listeners:
            self._early = [*self._early[-9:], (tell, words)]
        for listener in tuple(self._alert_listeners):
            listener(tell, words)

    def _look(self, area: str, incident: str | None) -> None:
        """Ask the AI, if it was chosen. It can only make things quieter."""
        cameras = self.cameras(area)
        if self.settings["ai"]["on"] and incident and cameras:
            self._start(self._async_look(area, incident, cameras[0]))

    async def _async_look(self, area: str, incident: str, camera: str) -> None:
        look = await self.actor.async_look(area, camera)
        if look.text:
            looks = self.memo.setdefault("looks", {})
            looks[f"{incident} {area}"] = look.text
            while len(looks) > 5:
                del looks[next(iter(looks))]
            self.story.looked(incident, area, self.now(), look.text)
        now = self.view()["incident"]
        if look.next_door and now and now["id"] == incident:
            self.handle(Quieten(area))

    def _start(self, work: Any) -> None:
        task = self.hass.async_create_background_task(work, f"{DOMAIN} work")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---------- Devices ----------

    def resolve(self, ref: Ref | None) -> str | None:
        """Give the entity a link leads to now."""
        return resolve_ref(self.hass, ref)[0]

    def _area(self, area_id: str | None) -> dict[str, Any]:
        return next((area for area in self.settings["areas"] if area["id"] == area_id), {})

    def cameras(self, area_id: str) -> list[str]:
        """Give an area's cameras, the main one first."""
        found = [self.resolve(ref) for ref in self._area(area_id).get("cameras", ())]
        return [entity_id for entity_id in found if entity_id]

    def _picture(self, incident: str) -> str | None:
        picture = self.story.picture(incident)
        return f"/api/{DOMAIN}/picture/{picture}" if picture else None

    @callback
    def _problem(self, key: str, text: str | None) -> None:
        if text is None:
            self._problems.pop(key, None)
        else:
            self._problems[key] = {"id": key, "text": text, "since": self.now()}
        self._changed()

    def problems(self) -> list[dict[str, Any]]:
        """Everything that needs a person's attention."""
        found = [
            {
                "id": f"device-{device}",
                "text": f"{failure['name']} isn’t answering.",
                "since": failure["since"],
            }
            for device, failure in self.failed.items()
        ]
        found += [
            {
                "id": f"blind-{area['id']}",
                "text": f"{area['name']}: nothing has been chosen to watch it.",
                "since": None,
            }
            for area in self._guarded["areas"]
            if view.blind(area)
        ]
        if self.store.damaged:
            found.append({"id": "settings", "text": self.store.damaged, "since": None})
        if self.code_lost:
            text = "The code has been lost, so only an administrator can turn Lookout off. "
            found.append({"id": "code", "text": f"{text}Set a new one in Setup.", "since": None})
        found += [
            {
                "id": f"blocked-{device}",
                "text": f"{self.watch.name(device)} has noticed someone for a long time. Until it "
                "stops, only the doors are watched at night, not movement inside.",
                "since": None,
            }
            for device in self.view()["blocked"]
        ]
        found += [*self._problems.values(), *self.watch.problems, *self.presence.problems]
        return found + self._tested

    # ---------- Who may do what ----------

    def is_tablet(self, user: Any) -> bool:
        """Whether an account belongs to a wall tablet, which anyone can touch."""
        return user.id in [tablet["user_id"] for tablet in self.settings["tablets"]]

    def needs_code(self, user: Any) -> bool:
        """Whether an account needs the code to turn off or stop."""
        if user.is_admin and not self.is_tablet(user):
            return False
        incident, users = self._trusted
        now = self.view()
        same = now["incident"] and now["incident"]["id"] == incident
        return not (same and user.id in users and now["level"] in _ALERTING)

    @property
    def code_lost(self) -> bool:
        """Whether there was a code, and it can't be used any more."""
        return not self.code.is_set and (self.code.damaged or bool(self.memo.get("code")))

    async def async_check_code(self, account: str, code: str | None) -> None:
        """Refuse unless the code is right."""
        if not self.code.is_set:
            why = "The code has been lost" if self.code_lost else "No code has been set"
            raise Refused("not_allowed", f"{why}, so only an administrator can.")
        if not code:
            raise Refused("wrong_code", "Enter the code.")
        try:
            right = await self.code.async_check(account, code)
        except CodeWait as err:
            raise Refused("wait", str(err)) from err
        if not right:
            raise Refused("wrong_code", "That code isn’t right.")

    def _refuse_unfinished(self) -> None:
        if not self.settings["finished"]:
            raise Refused("not_ready", "Finish setting up Lookout first.")

    def weakens(self, mode: Mode) -> bool:
        """Whether changing to this mode is what the code protects."""
        if mode is Mode.OFF:
            return self.mode is not Mode.OFF
        return mode is Mode.NIGHT and self.mode is Mode.AWAY

    async def async_change_mode(self, user: Any, mode: Mode, code: str | None) -> None:
        """Change the mode for an account."""
        if self.needs_code(user):
            await self.async_change_mode_with_code(user.id, user.name or "", mode, code)
            return
        self._refuse_unfinished()
        self.set_mode(mode, user.name or "")

    async def async_change_mode_with_code(
        self, account: str, by: str, mode: Mode, code: str | None
    ) -> None:
        """Change the mode for someone who needs the code."""
        self._refuse_unfinished()
        if self.weakens(mode):
            await self.async_check_code(account, code)
        self.set_mode(mode, by)

    async def async_press(
        self, user: Any, press: Press, area: str | None, code: str | None
    ) -> None:
        """Press a button for an account."""
        self._refuse_unfinished()
        if press in (Press.ITS_ME, Press.STOP, Press.ALL_OK) and self.needs_code(user):
            await self.async_check_code(user.id, code)
            if incident := self.view()["incident"]:
                same = self._trusted[0] == incident["id"]
                users = self._trusted[1] if same else set()
                self._trusted = incident["id"], users | {user.id}
        now = self.view()
        if press is Press.SOUND_AGAIN and not (now["incident"] or {}).get("can_sound"):
            raise Refused("invalid", "There is no alarm to sound the sirens for.")
        if press is Press.HAND_SIREN:
            able = [each["id"] for each in now["areas"] if each["hand_siren"]]
            if area not in able:
                raise Refused("invalid", "There is no siren to sound there.")
        self.handle(Pressed(press, user.name or "", area))

    def refuse_setup(self, user: Any, anyone_else: bool = True) -> None:
        """Keep a tablet's account from setting its way around the code."""
        if self.is_tablet(user) and self.mode is not Mode.OFF and anyone_else:
            text = "Turn Lookout off first. This account belongs to a wall tablet."
            raise Refused("not_allowed", text)

    # ---------- Tests ----------

    async def async_test_all(self, quiet: bool = False) -> list[dict[str, Any]]:
        """Test everything, and remember when."""
        results = await self.async_test(lambda: self.actor.async_test_all(self.phones, quiet))
        self.memo["tested_at"] = now = self.now()
        self._tested = [
            {"id": f"test-{index}", "text": f"{each['name']}: {each['text']}", "since": now}
            for index, each in enumerate(results)
            if not each["ok"]
        ]
        self._write_later()
        self._changed()
        return results

    async def async_test(self, test: Callable[[], Any]) -> list[dict[str, Any]]:
        """Run one test at a time, and none during an alarm."""
        if self.view()["level"] in _ALERTING:
            raise Refused("wait", "Lookout is busy with an alarm.")
        if self._testing:
            raise Refused("wait", "Another test is still running.")
        self._testing = True
        try:
            return await test()
        finally:
            self._testing = False

    # ---------- Pages and entities ----------

    def page(self, user: Any, shared: dict[str, Any] | None = None) -> dict[str, Any]:
        """Give what one account's page shows."""
        return {
            **(shared or view.everyone(self, self.now())),
            "admin": user.is_admin,
            "tablet": self.is_tablet(user),
            "needs_code": self.needs_code(user),
            "tablet_night": self.is_tablet(user) and self.routine.tablet_night(self.now()),
            "tablet_return": self.settings["tablet_return"],
            "tablet_touches": self.tablets.wants_touches(user),
            "showing": self.tablets.showing() if self.is_tablet(user) else None,
            "hide_sidebar": self.settings["hide_sidebar"]
            and (self.is_tablet(user) or not user.is_admin),
        }

    @callback
    def async_listen(self, listener: Callable[[bool], None]) -> CALLBACK_TYPE:
        """Call back after changes, with True when Lookout is closing."""
        return _listen(self._listeners, listener)

    @callback
    def async_listen_alerts(self, listener: Callable[[Tell, wording.Words], None]) -> CALLBACK_TYPE:
        """Call back with every alert and its words, first with any from before this started."""
        early, self._early = self._early, []
        for tell, words in early:
            self.hass.loop.call_soon(listener, tell, words)
        return _listen(self._alert_listeners, listener)

    @callback
    def _changed(self) -> None:
        """Tell pages now if the level or mode changed, or within half a second."""
        if not self._running:
            return
        now = self.view()
        wait = self._shown_at + _PAGES - self.hass.loop.time()
        if (now["mode"], now["level"]) != self._shown or wait <= 0:
            self.async_show()
        elif self._show_timer is None:
            self._show_timer = self.hass.loop.call_later(wait, self.async_show)

    @callback
    def async_show(self) -> None:
        """Bring pages and entities up to date now."""
        if self._show_timer:
            self._show_timer.cancel()
            self._show_timer = None
        now = self.view()
        self._shown = now["mode"], now["level"]
        self._shown_at = self.hass.loop.time()
        for listener in tuple(self._listeners):
            try:
                listener(False)
            except Exception:
                _LOGGER.exception("A page or entity couldn't be updated")

    # ---------- Remembering ----------

    def _remembered(self) -> dict[str, Any]:
        self._save_due = False
        return {"engine": self.engine.memory(), "memo": self.memo}

    def _write(self) -> asyncio.Task[None]:
        async def write() -> None:
            try:
                await self._memory.async_save(self._remembered())
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Not saved: %s", type(err).__name__)
                self._problem("memory_file", "Lookout can’t save, so a restart may turn it off.")
            else:
                self._problem_over("memory_file")

        return self.hass.async_create_background_task(write(), f"{DOMAIN} write")

    def _problem_over(self, key: str) -> None:
        if key in self._problems:
            self._problem(key, None)

    @callback
    def _write_later(self) -> None:
        # Asking again would put it off, for ever in a busy home.
        if not self._save_due:
            self._save_due = True
            self._memory.async_delay_save(self._remembered, _SAVE_LATER)

    async def _async_load_memory(self) -> dict[str, Any] | None:
        """What the rules remember. None when this is new, and empty when it can't be read."""
        there = await self.hass.async_add_executor_job(os.path.exists, self._memory.path)
        try:
            saved = await self._memory.async_load()
            if saved is None and not there:
                return None
            self.memo = saved["memo"] if isinstance(saved["memo"], dict) else {}
            return saved["engine"] if isinstance(saved["engine"], dict) else {}
        except (HomeAssistantError, KeyError, TypeError) as err:
            _LOGGER.error("What Lookout remembered can't be read: %s", type(err).__name__)
            return {}

    def _start_engine(self, memory: dict[str, Any] | None, now: float) -> list[Action]:
        config = self._config(now)
        try:
            self.engine = Engine(config, memory, now)
            actions = self.engine.start(now)
            mode = self.engine.view(now)["mode"]
        except Exception:
            _LOGGER.exception("The rules can't use what they remembered, so they start afresh")
            self.engine = Engine(config, {}, now)
            actions = self.engine.start(now)
            mode = None
        if memory is not None and memory.get("mode") != mode:
            text = "Lookout lost track after a restart, so it was turned off. Turn it on again."
            self._problem("memory", text)
            if self.settings["finished"]:
                # Whoever turned it on thinks it's guarding them.
                actions.append(Tell("lost_track", Level.URGENT, Mode.OFF, urgent=True))
        return actions


def _listen(listeners: list[Any], listener: Any) -> CALLBACK_TYPE:
    listeners.append(listener)

    @callback
    def stop() -> None:
        if listener in listeners:
            listeners.remove(listener)

    return stop


def _memory_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.memory", private=True, atomic_writes=True)


async def async_forget(hass: HomeAssistant) -> None:
    """Delete everything security has saved."""
    await async_forget_settings(hass)
    await async_forget_code(hass)
    await async_forget_history(hass)
    for name in ("memory", "sirens"):
        await Store(hass, 1, f"{DOMAIN}.{name}").async_remove()

    def tidy() -> None:
        # The copy kept when settings were damaged, and the folder the pictures were in.
        Path(hass.config.path(".storage", f"{DOMAIN}.security_unusable")).unlink(missing_ok=True)
        try:
            Path(hass.config.path(DOMAIN)).rmdir()
        except OSError:
            pass  # Never made, or someone put something else in it.

    await hass.async_add_executor_job(tidy)
    issues.async_forget(hass)
