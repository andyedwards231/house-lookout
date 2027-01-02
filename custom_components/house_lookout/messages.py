"""What pages may ask for: part 5 of docs/ARCHITECTURE.md. Every message is checked here."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import probatio as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import KEY_AUTHENTICATED, HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback

from . import issues
from .code import CodeError
from .const import DOMAIN
from .engine.types import Mode, Press
from .lookout import LOOKOUT, Lookout, Refused
from .settings import SettingsConflict, SettingsError, check_settings, setup_checks, setup_options

type Message = dict[str, Any]
type Answer = Callable[[Lookout, Any, Message], Awaitable[Any]]

_SHORT = vol.All(str, vol.Length(max=64))
_CODE = {vol.Optional("code"): vol.Any(None, _SHORT)}
_TIME = vol.All(vol.Any(int, float), vol.Range(min=0, max=4_000_000_000))
_MOST_EVENTS = 2000
_PICTURE_LASTS = timedelta(hours=1)
_COMMANDS: list[Any] = []


@callback
def async_setup_messages(hass: HomeAssistant) -> None:
    """Accept messages and serve pictures. Call once."""
    for command in _COMMANDS:
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(PictureView)


def _command(name: str, fields: dict[Any, Any] | None = None, admin: bool = False) -> Any:
    """Turn a function into a message, with its checks and its errors."""

    def wrap(answer: Answer) -> Answer:
        async def handle(
            hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: Message
        ) -> None:
            try:
                if (lookout := hass.data.get(LOOKOUT)) is None:
                    raise Refused("not_ready", "Lookout is still starting up.")
                if admin and not connection.user.is_admin:
                    raise Refused("not_allowed", "Only an administrator can do this.")
                result = await answer(lookout, connection.user, msg)
            except Refused as err:
                connection.send_error(msg["id"], err.code, str(err))
            except SettingsConflict as err:
                connection.send_error(msg["id"], "conflict", str(err))
            except (CodeError, SettingsError) as err:
                connection.send_error(msg["id"], "invalid", str(err))
            else:
                connection.send_result(msg["id"], result)

        schema = {vol.Required("type"): f"{DOMAIN}/{name}", **(fields or {})}
        _COMMANDS.append(
            websocket_api.websocket_command(schema)(websocket_api.async_response(handle))
        )
        return answer

    return wrap


# ---------- For everyone ----------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/security/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: Message
) -> None:
    """Send what the page shows now, and again after changes."""
    if (lookout := hass.data.get(LOOKOUT)) is None:
        connection.send_error(msg["id"], "not_ready", "Lookout is still starting up.")
        return
    last: Message | None = None

    @callback
    def send(closing: bool = False) -> None:
        nonlocal last
        if closing:  # The page asks again until Lookout is back.
            connection.send_message(websocket_api.event_message(msg["id"], None))
            return
        fresh = lookout.page(connection.user)
        now = fresh.pop("now")
        if fresh != last:
            last = fresh
            connection.send_message(websocket_api.event_message(msg["id"], {**fresh, "now": now}))

    connection.subscriptions[msg["id"]] = lookout.async_listen(send)
    connection.send_result(msg["id"])
    send()


_COMMANDS.append(ws_subscribe)


@_command("security/mode", {vol.Required("mode"): vol.In([str(mode) for mode in Mode]), **_CODE})
async def _mode(lookout: Lookout, user: Any, msg: Message) -> Message:
    await lookout.async_change_mode(user, Mode(msg["mode"]), msg.get("code"))
    return {}


@_command(
    "security/press",
    {
        vol.Required("press"): vol.In([str(press) for press in Press]),
        vol.Optional("area"): vol.Any(None, _SHORT),
        **_CODE,
    },
)
async def _press(lookout: Lookout, user: Any, msg: Message) -> Message:
    await lookout.async_press(user, Press(msg["press"]), msg.get("area"), msg.get("code"))
    return {}


@_command("security/touched")
async def _touched(lookout: Lookout, user: Any, msg: Message) -> Message:
    lookout.tablets.touched(user)
    return {}


@_command("security/history", {vol.Required("from"): _TIME, vol.Required("to"): _TIME})
async def _history(lookout: Lookout, user: Any, msg: Message) -> Message:
    found = lookout.history.query(msg["from"], msg["to"])[-_MOST_EVENTS:]
    return {"events": [_event(lookout.hass, event) for event in found]}


def _event(hass: HomeAssistant, event: Message) -> Message:
    names = ("id", "at", "end", "key", "level", "area", "text", "why", "practice", "mode")
    sent = {name: event[name] for name in names if name in event}
    picture = None
    if event["pictures"]:
        # Outside, the last one is the closest look. Inside, the first shows who came in.
        outside = event["key"] in ("seen", "lingering", "still_there")
        found = event["pictures"][-1 if outside else 0]
        picture = async_sign_path(hass, f"/api/{DOMAIN}/picture/{found}", _PICTURE_LASTS)
    return {**sent, "picture": picture}


class PictureView(HomeAssistantView):
    """Saved pictures, for signed-in people and signed addresses only."""

    url = f"/api/{DOMAIN}/picture/{{picture_id}}"
    name = f"api:{DOMAIN}:picture"
    requires_auth = False  # Checked below, because an address that ran out isn't a failed login.

    async def get(self, request: web.Request, picture_id: str) -> web.StreamResponse:
        """Send a picture. An ID is only ever looked up, never made into a path."""
        if not request.get(KEY_AUTHENTICATED):
            raise web.HTTPForbidden
        lookout = request.app["hass"].data.get(LOOKOUT)
        path = None
        if lookout and re.fullmatch(r"[0-9a-f]{32}", picture_id):
            path = lookout.history.picture_path(picture_id)
        if path is None:
            raise web.HTTPNotFound
        headers = {"Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff"}
        return web.FileResponse(path, headers=headers)


# ---------- Setup ----------


@_command("setup/get", admin=True)
async def _get(lookout: Lookout, user: Any, msg: Message) -> Message:
    return {
        "revision": lookout.store.revision,
        "settings": lookout.settings,
        "code_set": lookout.code.is_set,
        "options": setup_options(lookout.hass, await lookout.hass.auth.async_get_users()),
    }


@_command("setup/save", {vol.Required("revision"): int, vol.Required("settings"): dict}, admin=True)
async def _save(lookout: Lookout, user: Any, msg: Message) -> Message:
    lookout.refuse_setup(user)
    revision = await lookout.store.async_save(msg["revision"], msg["settings"])
    await lookout.async_new_settings()
    return {"revision": revision}


@_command("setup/code", {vol.Required("code"): _SHORT}, admin=True)
async def _set_code(lookout: Lookout, user: Any, msg: Message) -> Message:
    # With no code and no other administrator, this is the only way to turn Lookout off.
    stuck = not lookout.code.is_set and await issues.async_nobody_else(lookout)
    lookout.refuse_setup(user, anyone_else=not stuck)
    await lookout.code.async_set(msg["code"])
    lookout.async_show()
    await issues.async_refresh(lookout)
    return {}


@_command(
    "setup/test",
    {
        vol.Required("what"): vol.In(["siren", "speaker", "phone", "light", "all"]),
        # Not "id": that is the number Home Assistant gives every message.
        vol.Optional("target"): vol.Any(None, vol.All(str, vol.Length(max=255))),
    },
    admin=True,
)
async def _test(lookout: Lookout, user: Any, msg: Message) -> Message:
    what, chosen = msg["what"], msg.get("target")
    if what == "all":
        return {"results": await lookout.async_test_all()}
    if not chosen:
        raise Refused("invalid", "Choose what to test.")
    test = {
        "siren": lookout.actor.async_test_siren,
        "speaker": lookout.actor.async_test_speaker,
        "phone": lookout.phones.async_test_phone,
        "light": lookout.actor.async_test_lights,
    }[what]
    return {"results": await lookout.async_test(lambda: test(chosen))}


@_command("setup/check", {vol.Required("settings"): dict}, admin=True)
async def _check(lookout: Lookout, user: Any, msg: Message) -> Message:
    settings = check_settings(msg["settings"])
    return {"checks": setup_checks(lookout.hass, settings, lookout.code.is_set)}


@_command("setup/finish", admin=True)
async def _finish(lookout: Lookout, user: Any, msg: Message) -> Message:
    lookout.refuse_setup(user)
    if not lookout.settings["areas"]:
        raise Refused("invalid", "Add an area to watch first.")
    revision = await lookout.store.async_finish()
    await lookout.async_new_settings()
    return {"revision": revision}
