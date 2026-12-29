"""House Lookout: house pages and home security in the sidebar.

The two halves start by themselves, so a fault in one never stops the other.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import issues, lookout
from .act import async_setup_sounds
from .const import DOMAIN
from .lookout import LOOKOUT, Lookout
from .messages import async_setup_messages
from .pages import HousePages, async_forget
from .panel import async_hide_panel, async_setup_files, async_show_panel

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.SENSOR,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the page's files and accept its messages."""
    await async_setup_files(hass)
    await async_setup_sounds(hass)
    async_setup_messages(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[HousePages | None]) -> bool:
    """Start security first, then the house pages, and show them in the sidebar."""
    await _async_start_security(hass, entry)
    entry.runtime_data = None
    pages = HousePages(hass)
    try:
        await pages.async_start()
        entry.runtime_data = pages
    except Exception:
        _LOGGER.exception("The house pages couldn't start. Security isn't affected")
    try:
        await async_show_panel(hass)
    except Exception:
        _LOGGER.exception("The page couldn't be added to the sidebar. Security isn't affected")
    return True


async def _async_start_security(hass: HomeAssistant, entry: ConfigEntry) -> None:
    security = Lookout(hass)
    try:
        await security.async_start()
    except Exception:
        _LOGGER.exception("Security couldn't start, so nothing is guarded")
        await security.async_stop()
        issues.async_not_started(hass)
        return
    hass.data[LOOKOUT] = security
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[HousePages | None]) -> bool:
    """Stop everything."""
    if LOOKOUT in hass.data:
        if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
            return False
        await hass.data.pop(LOOKOUT).async_stop()
    # A reload keeps the sidebar entry. Without it, Home Assistant sends an open
    # tablet to another page, and nobody is there to bring it back.
    if entry.disabled_by:
        async_hide_panel(hass)
    if entry.runtime_data:
        await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take the page out of the sidebar and forget everything once it is deleted."""
    async_hide_panel(hass)
    await async_forget(hass)
    await lookout.async_forget(hass)
