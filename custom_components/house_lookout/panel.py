"""The page: its sidebar entry, its files and its messages."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import probatio as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .layout import LayoutError
from .pages import HousePages, RevisionConflict

_FILES = Path(__file__).parent / "frontend"
_FILES_URL = f"/{DOMAIN}_files"
_ELEMENT = "house-lookout-page"
URL_PATH = "house-lookout"
_VERSION = f"{DOMAIN}_version"


def _fingerprint() -> str:
    """Identify the page's code, so browsers never keep an old copy."""
    digest = hashlib.sha256()
    for path in sorted(_FILES.glob("*.js")):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


async def async_setup_files(hass: HomeAssistant) -> None:
    """Serve the page's files and accept its messages, once."""
    hass.data[_VERSION] = await hass.async_add_executor_job(_fingerprint)
    # The version is part of the folder, so every script in it is fetched afresh.
    await hass.http.async_register_static_paths(
        [StaticPathConfig(f"{_FILES_URL}/{hass.data[_VERSION]}", str(_FILES), cache_headers=True)]
    )
    for command in (ws_subscribe, ws_edit, ws_save):
        websocket_api.async_register_command(hass, command)


async def async_show_panel(hass: HomeAssistant) -> None:
    """Add the page to the sidebar for everyone, including the tablet's account."""
    if frontend.async_panel_exists(hass, URL_PATH):
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=URL_PATH,
        webcomponent_name=_ELEMENT,
        sidebar_title="Lookout",
        sidebar_icon="mdi:shield-home",
        module_url=f"{_FILES_URL}/{hass.data[_VERSION]}/panel.js",
        require_admin=False,
        handle_safe_area=True,
    )


@callback
def async_hide_panel(hass: HomeAssistant) -> None:
    """Take the page out of the sidebar."""
    if frontend.async_panel_exists(hass, URL_PATH):
        frontend.async_remove_panel(hass, URL_PATH)


def _panel(hass: HomeAssistant) -> HousePages | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    return None


def _not_ready(connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_error(msg["id"], "not_ready", "House Lookout is still starting up.")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the layout now, and again whenever it changes."""
    if (panel := _panel(hass)) is None:
        _not_ready(connection, msg)
        return
    last: dict[str, Any] | None = None

    @callback
    def send(closing: bool = False) -> None:
        nonlocal last
        fresh = None
        if not closing:
            fresh = {**panel.view(connection.user.is_admin), "version": hass.data[_VERSION]}
            if fresh == last:
                return
        last = fresh
        connection.send_message(websocket_api.event_message(msg["id"], fresh))

    connection.subscriptions[msg["id"]] = panel.async_listen(send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/edit"})
@websocket_api.require_admin
@callback
def ws_edit(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send an administrator the layout to edit."""
    if (panel := _panel(hass)) is None:
        _not_ready(connection, msg)
        return
    connection.send_result(msg["id"], panel.edit())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save",
        vol.Required("revision"): int,
        vol.Required("layout"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save an administrator's layout."""
    if (panel := _panel(hass)) is None:
        _not_ready(connection, msg)
        return
    try:
        revision = await panel.async_save(msg["revision"], msg["layout"])
    except RevisionConflict as err:
        connection.send_error(msg["id"], "conflict", str(err))
    except LayoutError as err:
        connection.send_error(msg["id"], "invalid", str(err))
    else:
        connection.send_result(msg["id"], {"revision": revision})
