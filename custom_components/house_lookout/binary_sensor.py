"""Yes or no: someone outside, something wrong, practising."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .engine.types import Kind
from .entity import LookoutEntity
from .lookout import LOOKOUT


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensors."""
    lookout = hass.data[LOOKOUT]
    add([Outside(lookout, "outside"), Fault(lookout, "fault"), Practice(lookout, "practice")])


class Outside(LookoutEntity, BinarySensorEntity):
    """Whether anyone is seen outside now, in every mode."""

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    @callback
    def read(self) -> None:
        """Look at every area that isn't inside."""
        self._attr_is_on = any(
            area["kind"] != Kind.INSIDE and self.lookout.watch.sees(area["id"]) is not None
            for area in self.lookout.view()["areas"]
        )


class Fault(LookoutEntity, BinarySensorEntity):
    """Whether anything needs attention."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @callback
    def read(self) -> None:
        """Look for problems."""
        self._attr_is_on = bool(self.lookout.problems())


class Practice(LookoutEntity, BinarySensorEntity):
    """Whether a break-in would be silent, because Lookout is practising."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @callback
    def read(self) -> None:
        """Look at when practice ends."""
        until = self.lookout.view()["practice_until"]
        self._attr_is_on = self.lookout.settings["finished"] and until is not None
