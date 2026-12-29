"""Keeps the saved layout, and tells open pages when it needs drawing again."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .house import async_import_wall_panel
from .layout import (
    Layout,
    LayoutError,
    blank_layout,
    check_layout,
    edit_details,
    layout_problems,
    prepare_save,
    rebind,
    resolve_layout,
    shown_refs,
    upgrade_layout,
)

_LOGGER = logging.getLogger(__name__)
_VERSION, _MINOR = 1, 1
_SETTLE = 0.3  # Registry changes come in bursts.
_WRITE_DELAY = 10


class RevisionConflict(LayoutError):
    """Someone else saved the layout first."""


class LayoutStore(Store[dict[str, Any]]):
    """The layout file."""

    def __init__(self, hass: HomeAssistant, key: str = f"{DOMAIN}.layout") -> None:
        """Open the file."""
        super().__init__(hass, _VERSION, key, minor_version=_MINOR, atomic_writes=True)

    async def _async_migrate_func(self, old_major: int, old_minor: int, data: Any) -> Any:
        """Bring a file from an older version up to date."""
        return {
            "revision": data.get("revision", 0),
            "layout": upgrade_layout(data.get("layout", data)),
        }


class HousePages:
    """The house pages."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare the panel."""
        self.hass = hass
        self.layout: Layout = {}
        self.revision = 0
        self._store = LayoutStore(hass)
        self._listeners: list[Callable[[bool], None]] = []
        self._stops: list[CALLBACK_TYPE] = []
        self._settling: CALLBACK_TYPE | None = None
        self._unregistered: tuple[frozenset[str], CALLBACK_TYPE] | None = None

    async def async_start(self) -> None:
        """Load the layout, or make the first one, then follow the registries."""
        await self._async_load()
        bus = self.hass.bus
        self._stops = [
            bus.async_listen(event, self._changed)
            for event in (
                er.EVENT_ENTITY_REGISTRY_UPDATED,
                dr.EVENT_DEVICE_REGISTRY_UPDATED,
                ar.EVENT_AREA_REGISTRY_UPDATED,
            )
        ]
        if not self.hass.is_running:
            self._stops.append(bus.async_listen(EVENT_HOMEASSISTANT_STARTED, self._changed))
        self._watch_unregistered()

    async def _async_load(self) -> None:
        saved = await self._store.async_load()
        first = saved is None
        if saved is not None:
            try:
                self.layout = check_layout(upgrade_layout(saved.get("layout")))
                self.revision = int(saved.get("revision", 0))
            except (LayoutError, AttributeError, TypeError, ValueError) as err:
                # Keep the unreadable copy, and keep the wall working.
                _LOGGER.error(
                    "The saved house pages layout can't be used, so a new one was made. "
                    "The old one is kept in %s.layout_unusable: %s",
                    DOMAIN,
                    err,
                )
                await LayoutStore(self.hass, f"{DOMAIN}.layout_unusable").async_save(
                    {"revision": 0, "layout": saved}
                )
                saved = None
        if saved is None:
            copied = await async_import_wall_panel(self.hass) if first else None
            self.layout = copied or blank_layout()
            rebind(self.hass, self.layout)
            self.revision += 1
            await self._store.async_save(self._data())
        elif rebind(self.hass, self.layout):
            self._store.async_delay_save(self._data, _WRITE_DELAY)

    async def async_stop(self) -> None:
        """Stop following changes and tell open pages to come back later."""
        while self._stops:
            self._stops.pop()()
        if self._settling:
            self._settling()
            self._settling = None
        if self._unregistered:
            self._unregistered[1]()
            self._unregistered = None
        for listener in tuple(self._listeners):
            listener(True)
        self._listeners.clear()
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {"revision": self.revision, "layout": self.layout}

    # ----- Open pages -----

    @callback
    def async_listen(self, listener: Callable[[bool], None]) -> CALLBACK_TYPE:
        """Call back after changes, with True when the panel is closing."""
        self._listeners.append(listener)

        @callback
        def stop() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return stop

    @callback
    def view(self, admin: bool) -> dict[str, Any]:
        """Return what a page draws. Only administrators hear about problems."""
        view = {"revision": self.revision, "layout": resolve_layout(self.hass, self.layout)}
        if admin:
            view["problems"] = len(layout_problems(self.hass, self.layout))
        return view

    @callback
    def edit(self) -> dict[str, Any]:
        """Return what the Edit page needs."""
        return {"revision": self.revision, **edit_details(self.hass, self.layout)}

    async def async_save(self, revision: int, value: Any) -> int:
        """Save an edited layout, unless a newer one was saved meanwhile."""
        if revision != self.revision:
            raise RevisionConflict(
                "Someone else changed the house pages while you were editing. Nothing was saved."
            )
        layout = prepare_save(self.hass, self.layout, value)
        # Nothing above waits, so two saves can't both pass the check.
        self.layout = layout
        self.revision += 1
        await self._store.async_save(self._data())
        self._refresh()
        return self.revision

    # ----- Following changes -----

    @callback
    def _changed(self, _event: Event) -> None:
        if self._settling is None:
            self._settling = async_call_later(self.hass, _SETTLE, self._settled)

    @callback
    def _settled(self, _now: Any) -> None:
        self._settling = None
        if rebind(self.hass, self.layout):
            self._store.async_delay_save(self._data, _WRITE_DELAY)
        self._refresh()

    @callback
    def _refresh(self) -> None:
        self._watch_unregistered()
        for listener in tuple(self._listeners):
            listener(False)

    @callback
    def _watch_unregistered(self) -> None:
        """Entities outside the registry only announce themselves by their state."""
        wanted = frozenset(
            ref["entity_id"]
            for ref in shown_refs(self.layout)
            if er.async_get(self.hass).entities.get(ref["entity_id"]) is None
        )
        if self._unregistered:
            if self._unregistered[0] == wanted:
                return
            self._unregistered[1]()
            self._unregistered = None
        if not wanted:
            return

        @callback
        def came_or_went(event: Event[EventStateChangedData]) -> None:
            if event.data["old_state"] is None or event.data["new_state"] is None:
                self._changed(event)

        self._unregistered = (
            wanted,
            async_track_state_change_event(self.hass, wanted, came_or_went),
        )


async def async_forget(hass: HomeAssistant) -> None:
    """Delete the saved layout."""
    await LayoutStore(hass).async_remove()
