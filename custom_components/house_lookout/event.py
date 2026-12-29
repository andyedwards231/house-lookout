"""Every alert as an event, so automations can add their own."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ALERTS
from .engine.types import Tell
from .entity import LookoutEntity
from .lookout import LOOKOUT
from .wording import Words


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the event entity."""
    add([Alerts(hass.data[LOOKOUT], "alert")])


class Alerts(LookoutEntity, EventEntity):
    """The latest alert."""

    _attr_event_types = list(ALERTS)

    async def async_added_to_hass(self) -> None:
        """Hear of alerts, and nothing else."""
        self.async_on_remove(self.lookout.async_listen_alerts(self._alert))

    @callback
    def _alert(self, tell: Tell, words: Words) -> None:
        if tell.key not in ALERTS:
            return
        about = {
            "level": str(tell.level),
            "urgent": tell.urgent,
            "area": tell.area,
            "title": words.title,
            "message": words.message,
        }
        self._trigger_event(tell.key, about)
        self.async_write_ha_state()
