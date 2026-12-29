"""What every Lookout entity has in common."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .lookout import Lookout


class LookoutEntity(Entity):
    """Follows Lookout. It never needs asking."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, lookout: Lookout, key: str) -> None:
        """Prepare."""
        self.lookout = lookout
        self._attr_translation_key = key
        self._attr_unique_id = f"{DOMAIN}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "lookout")},
            name="House Lookout",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Begin following."""
        self.read()
        self.async_on_remove(self.lookout.async_listen(self._changed))

    @callback
    def read(self) -> None:
        """Take what this entity shows from Lookout."""

    @callback
    def _changed(self, closing: bool) -> None:
        if not closing:
            self.read()
            self.async_write_ha_state()
