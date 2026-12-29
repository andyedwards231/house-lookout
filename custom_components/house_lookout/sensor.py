"""How things are now, and why."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import view
from .engine.types import Level
from .entity import LookoutEntity
from .lookout import LOOKOUT


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensors."""
    lookout = hass.data[LOOKOUT]
    add([Status(lookout, "status"), Reason(lookout, "reason")])


class Status(LookoutEntity, SensorEntity):
    """How serious it is."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [str(level) for level in Level]

    @callback
    def read(self) -> None:
        """Take the level."""
        self._attr_native_value = self.lookout.view()["level"]


class Reason(LookoutEntity, SensorEntity):
    """The same words as at the top of the page."""

    @callback
    def read(self) -> None:
        """Take the headline and the sentence under it."""
        page = view.everyone(self.lookout, self.lookout.now())
        headline, detail = page["headline"], page["detail"]
        end = "" if headline.endswith(("?", ".")) else "."
        text = f"{headline}{end} {detail}" if detail else headline
        self._attr_native_value = text[:255]
