"""A quiet test of everything."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .engine.types import Mode
from .entity import LookoutEntity
from .lookout import LOOKOUT, Refused


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the button."""
    add([TestEverything(hass.data[LOOKOUT], "test")])


class TestEverything(LookoutEntity, ButtonEntity):
    """Anyone can press this, so it leaves out what can't be made quiet and wakes nobody."""

    __test__ = False  # Not a test, whatever pytest makes of the name.
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Test. Anything that fails is listed with the problems."""
        if self.lookout.mode is not Mode.OFF:
            raise ServiceValidationError("Turn Lookout off before you test it.")
        try:
            await self.lookout.async_test_all(quiet=True)
        except Refused as err:
            raise ServiceValidationError(str(err)) from err
