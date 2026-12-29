"""Tells phones, and hears what is tapped on them.

What the phone apps understand was checked against the companion app's own guides, and how to
reach each phone against Home Assistant's mobile_app.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from . import wording
from .act import Faults, Problem, Resolve, Result, as_area, call
from .engine.types import Action, Clear, Level, Mode, Press, Pressed, Tell

_LOGGER = logging.getLogger(__name__)

PAGE = "/house-lookout?tab=lookout"
_EVENT = "mobile_app_notification_action"
_PREFIX = "HOUSE_LOOKOUT"
_SEND = 15  # Seconds a phone's push service has. mobile_app itself allows 10.
_TRIES = 3  # For an urgent alert.
_LOOK_FOR, _LOOK_EVERY = 180, 2  # Seconds, for a phone that isn’t there as Home Assistant starts.
_PICTURE_LASTS = timedelta(hours=24)

# An iPhone must be unlocked for these. Android opens the page for them instead.
_UNLOCK = {Press.ITS_ME, Press.STOP, Press.ALL_OK, Press.HAND_SIREN, Press.SOUND_AGAIN}
_RED = {Press.HAND_SIREN, Press.SOUND_AGAIN}
_DIRECT_ON_ANDROID = {Press.FINE, Press.GOING_OUT}
# How long a button works. "It's me" belongs to a countdown, so not for long.
_LASTS = {Press.ITS_ME: 300}
_LASTS_USUALLY = 3600


@dataclass(frozen=True, slots=True)
class _Live:
    """A notification whose buttons still work."""

    presses: frozenset[Press]
    device_id: str
    incident: str | None
    area: str | None
    sent: float


@dataclass(frozen=True, slots=True)
class _Phone:
    device_id: str
    name: str
    service: str
    apple: bool


class Phones:
    """Phones with the Home Assistant app."""

    def __init__(
        self,
        hass: HomeAssistant,
        settings: dict[str, Any],
        resolve: Resolve,
        problem: Problem,
        pressed: Callable[[Pressed, str], None],
        picture: Callable[[str], str | None],
        now: Callable[[], float] = time.time,
    ) -> None:
        """Prepare.

        pressed gets the press, with the person's name in by, and the phone's device ID.
        picture gives the path of an incident's latest picture, unsigned, or None.
        """
        self.hass = hass
        self.settings = settings
        self.resolve = resolve
        self.faults = Faults(problem)
        self._pressed = pressed
        self._picture = picture
        self._now = now
        self._live: dict[str, _Live] = {}
        self._told: dict[str, set[str]] = {}  # Incident to the phones that heard of it.
        self._sending: dict[str, set[asyncio.Task[None]]] = {}
        self._stop: Callable[[], None] | None = None

    @callback
    def async_start(self) -> None:
        """Listen for buttons."""
        self._stop = self.hass.bus.async_listen(_EVENT, self._tapped)

    @callback
    def async_stop(self) -> None:
        """Stop listening. Every button stops working."""
        if self._stop:
            self._stop()
            self._stop = None
        self._live.clear()

    async def async_finish(self, seconds: float = 3) -> None:
        """Give alerts on their way a moment, then give up on them."""
        tasks = [task for tasks in self._sending.values() for task in tasks]
        if tasks:
            _, late = await asyncio.wait(tasks, timeout=seconds)
            for task in late:
                task.cancel()

    @callback
    def update(self, settings: dict[str, Any]) -> None:
        """Use new settings."""
        self.settings = settings

    @callback
    def do(self, action: Action) -> None:
        """Start telling phones, or taking an alert away. Other actions are ignored."""
        try:
            match action:
                case Tell(phone=True):
                    self._tell(action)
                case Clear(incident=incident):
                    self._clear(incident)
        except Exception as err:  # One bad setting must not stop the actions after it.
            _LOGGER.exception("Could not tell the phones")
            self.faults.bad("phones", "Lookout couldn’t send an alert to phones.", err)
        else:
            self.faults.good("phones")

    # ---------- Sending ----------

    def _chosen(self, tell: Tell) -> list[str]:
        # Off has no list of its own, and what is said then matters to everyone.
        modes = (Mode.NIGHT, Mode.AWAY) if tell.mode is Mode.OFF else (tell.mode,)
        chosen = [each for mode in modes for each in self.settings.get(mode, {}).get("phones", ())]
        if tell.backup:
            chosen += self.settings.get("backup") or ()
        return list(dict.fromkeys(chosen))

    def _find(self, device_id: str) -> _Phone | None:
        """Find how to reach a phone, the way mobile_app's own device action does."""
        device = dr.async_get(self.hass).async_get(device_id)
        service = (self.hass.data.get("mobile_app") or {}).get("notify")
        if device is None or service is None:
            return None
        entry = self.hass.config_entries.async_get_entry(device.config_entry_id)
        if entry is None or entry.domain != "mobile_app":
            return None
        for name, webhook_id in service.registered_targets.items():
            if webhook_id == entry.data.get("webhook_id"):
                return _Phone(
                    device_id,
                    self._phone_name(device_id),
                    f"notify.{name}",
                    entry.data.get("manufacturer") == "Apple",
                )
        return None

    def _tell(self, tell: Tell) -> None:
        area = next((a for a in self.settings.get("areas") or () if a["id"] == tell.area), {})
        words = wording.message(tell.key, wording.named(tell.params, self._name_of), as_area(area))
        picture = self._signed_picture(tell, area)
        for device_id in self._chosen(tell):
            incident = tell.incident or ""
            if incident:
                self._told.setdefault(incident, set()).add(device_id)
            if phone := self._find(device_id):
                self._start(incident, self._send_to(phone, tell, words, area, picture))
                continue
            text = f"{self._phone_name(device_id)} can’t be reached. Open the Home Assistant app on it."
            self.faults.bad(f"phone:{device_id}", text)
            if tell.urgent:
                self._start(incident, self._send_later(device_id, tell, words, area, picture))

    def _send_to(
        self,
        phone: _Phone,
        tell: Tell,
        words: wording.Words,
        area: dict[str, Any],
        picture: str | None,
    ) -> Any:
        data = self._apple(tell, area) if phone.apple else self._android(tell)
        data["tag"] = _tag(tell)
        if picture:
            data["image"] = picture
        if actions := self._buttons(tell, phone):
            data["actions"] = actions
        message = {"title": words.title, "message": words.message, "data": data}
        return self._send(phone, message, _TRIES if tell.urgent else 1)

    async def _send_later(self, device_id: str, *what: Any) -> None:
        """Keep looking for a phone. Home Assistant may still be starting."""
        for _ in range(_LOOK_FOR // _LOOK_EVERY):
            await asyncio.sleep(_LOOK_EVERY)
            if phone := self._find(device_id):
                await self._send_to(phone, *what)
                return

    def _phone_name(self, device_id: str) -> str:
        device = dr.async_get(self.hass).async_get(device_id)
        return (device and (device.name_by_user or device.name)) or "A phone"

    def _name_of(self, entity_id: str) -> str | None:
        state = self.hass.states.get(entity_id)
        return state.name if state else None

    def _signed_picture(self, tell: Tell, area: dict[str, Any]) -> str | None:
        """Give a picture a locked phone can open, or the camera itself if there's none yet."""
        if tell.incident is None:
            return None
        try:
            path = self._picture(tell.incident)
            if path is None and (camera := self._camera(area)):
                path = f"/api/camera_proxy/{camera}"
            if path is None:
                return None
            # The content user's signature, so it doesn't end when somebody signs out.
            return async_sign_path(self.hass, path, _PICTURE_LASTS, use_content_user=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No picture for the alert: %s", type(err).__name__)
            return None

    def _camera(self, area: dict[str, Any]) -> str | None:
        found = (self.resolve(ref) for ref in area.get("cameras") or ())
        return next((each for each in found if each and each.startswith("camera.")), None)

    def _apple(self, tell: Tell, area: dict[str, Any]) -> dict[str, Any]:
        if tell.urgent:
            push: dict[str, Any] = {
                "sound": {"name": "default", "critical": 1, "volume": 1.0},
                "interruption-level": "critical",
            }
        elif tell.level is Level.QUIET:
            push = {"interruption-level": "active"}
        else:
            push = {"sound": "default", "interruption-level": "time-sensitive"}
        data = {"url": PAGE, "group": "house-lookout", "push": push}
        if tell.incident and (camera := self._camera(area)):
            data["entity_id"] = camera  # Live when the notification is held down.
        return data

    def _android(self, tell: Tell) -> dict[str, Any]:
        data: dict[str, Any] = {"clickAction": PAGE, "group": "house-lookout"}
        if tell.level is Level.QUIET and not tell.urgent:
            return data | {"channel": "House Lookout"}
        # Android keeps a channel's importance from its first use, so alerts have their own.
        channel = "alarm_stream" if tell.urgent else "House Lookout alerts"
        return data | {"channel": channel, "importance": "high", "ttl": 0, "priority": "high"}

    def _buttons(self, tell: Tell, phone: _Phone) -> list[dict[str, Any]]:
        direct = [each for each in tell.buttons if phone.apple or each in _DIRECT_ON_ANDROID]
        actions: list[dict[str, Any]] = []
        if direct:
            self._forget_old()
            token = secrets.token_urlsafe(24)
            self._live[token] = _Live(
                frozenset(direct), phone.device_id, tell.incident, tell.area, self._now()
            )
        for press in direct:
            each: dict[str, Any] = {
                "action": f"{_PREFIX}.{press}.{token}",
                "title": wording.button(press),
            }
            if phone.apple:
                each["authenticationRequired"] = press in _UNLOCK
                each["destructive"] = press in _RED
            actions.append(each)
        if len(direct) < len(tell.buttons):
            actions.append({"action": "URI", "title": wording.OPEN_BUTTON, "uri": PAGE})
        return actions

    async def _send(self, phone: _Phone, message: dict[str, Any], tries: int) -> None:
        key = f"phone:{phone.device_id}"
        for left in reversed(range(tries)):
            try:
                await call(self.hass, phone.service, message, _SEND)
            except Exception as err:  # noqa: BLE001
                if not left:
                    self.faults.bad(key, f"{phone.name} didn’t get an alert.", err)
                    return
                await asyncio.sleep(2)
            else:
                self.faults.good(key)
                return

    def _start(self, incident: str, work: Any) -> None:
        task = self.hass.async_create_background_task(work, "house_lookout phone")
        tasks = self._sending.setdefault(incident, set())
        tasks.add(task)

        def done(_: Any) -> None:
            tasks.discard(task)
            if not tasks and self._sending.get(incident) is tasks:
                del self._sending[incident]

        task.add_done_callback(done)

    def _clear(self, incident: str) -> None:
        self._live = {k: live for k, live in self._live.items() if live.incident != incident}
        # An alert still on its way would arrive after it was cleared.
        for task in self._sending.pop(incident, ()):
            task.cancel()
        data = {"tag": f"house-lookout-{incident}", "ttl": 0, "priority": "high"}
        for device_id in self._told.pop(incident, ()):
            if phone := self._find(device_id):
                message = {"message": "clear_notification", "data": data}
                # Not kept under the incident, so a new alert for it can't be mixed up with this.
                self._start("", self._send(phone, message, 2))

    async def async_test_phone(self, device_id: str) -> list[Result]:
        """Send one phone a silent message."""
        if (phone := self._find(device_id)) is None:
            text = "It can’t be reached. Open the Home Assistant app on it."
            return [{"name": self._phone_name(device_id), "ok": False, "text": text}]
        data: dict[str, Any] = {"tag": "house-lookout-test"}
        if phone.apple:
            data["push"] = {"sound": "none", "interruption-level": "passive"}
        else:
            data |= {"channel": "House Lookout tests", "importance": "low"}
        message = {
            "title": "Test from Lookout",
            "message": "This phone can get alerts.",
            "data": data,
        }
        ok = True
        text = "Sent without a sound. Check that it arrived."
        try:
            await call(self.hass, phone.service, message, _SEND)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Test failed: %s", type(err).__name__)
            ok, text = False, "It couldn’t be sent. Open the Home Assistant app on the phone."
        return [{"name": phone.name, "ok": ok, "text": text}]

    async def async_test_all(self) -> list[Result]:
        """Send every chosen phone a silent message."""
        chosen = [
            *self.settings.get(Mode.NIGHT, {}).get("phones", ()),
            *self.settings.get(Mode.AWAY, {}).get("phones", ()),
            *(self.settings.get("backup") or ()),
        ]
        done = await asyncio.gather(
            *(self.async_test_phone(each) for each in dict.fromkeys(chosen))
        )
        return [result for results in done for result in results]

    # ---------- Hearing ----------

    @callback
    def _tapped(self, event: Event) -> None:
        """Accept a button only from a notification of ours that is still live, and once."""
        parts = str(event.data.get("action", "")).split(".")
        if len(parts) != 3 or parts[0] != _PREFIX:
            return
        now = self._now()
        self._forget_old()
        live = self._live.get(parts[2])
        if live is None or parts[1] not in live.presses:
            _LOGGER.info("Ignored a button from an alert that is over")
            return
        press = Press(parts[1])
        if now - live.sent >= _LASTS.get(press, _LASTS_USUALLY):
            _LOGGER.info("Ignored a button that was tapped too late")
            return
        del self._live[parts[2]]
        self.hass.async_create_task(
            self._pass_on(press, live, event.context.user_id), "house_lookout button"
        )

    def _forget_old(self) -> None:
        oldest = self._now() - _LASTS_USUALLY
        self._live = {token: live for token, live in self._live.items() if live.sent > oldest}

    async def _pass_on(self, press: Press, live: _Live, user_id: str | None) -> None:
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        by = (user and user.name) or self._phone_name(live.device_id)
        area = live.area if press is Press.HAND_SIREN else None
        self._pressed(Pressed(press, by, area), live.device_id)


def _tag(tell: Tell) -> str:
    """Alerts with the same tag replace each other on the phone."""
    if tell.incident:
        return f"house-lookout-{tell.incident}"
    about = tell.params.get("device") or tell.params.get("name") or tell.area or ""
    return f"house-lookout-{tell.key}-{about}"
