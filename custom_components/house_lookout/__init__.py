"""House Lookout: house pages and home security in the sidebar."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .pages import HousePages, async_forget
from .panel import async_hide_panel, async_setup_files, async_show_panel

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the page's files and accept its messages."""
    await async_setup_files(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[HousePages]) -> bool:
    """Start the panel and show it in the sidebar."""
    panel = HousePages(hass)
    await panel.async_start()
    entry.runtime_data = panel
    try:
        await async_show_panel(hass)
    except Exception:
        await panel.async_stop()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[HousePages]) -> bool:
    """Stop the panel."""
    # A reload keeps the sidebar entry. Without it, Home Assistant sends an open
    # tablet to another page, and nobody is there to bring it back.
    if entry.disabled_by:
        async_hide_panel(hass)
    await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take the panel out of the sidebar and forget the layout once it is deleted."""
    async_hide_panel(hass)
    await async_forget(hass)
