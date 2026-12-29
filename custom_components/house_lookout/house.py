"""The one-time copy of the house pages from the older Wall Panel integration.

It reads the older integration's file and changes nothing in it.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import STORAGE_DIR
from homeassistant.util.json import load_json

from .layout import Layout, check_layout, upgrade_layout

_LOGGER = logging.getLogger(__name__)
_KEY = "wall_panel.layout"
_VERSION = 1


async def async_import_wall_panel(hass: HomeAssistant) -> Layout | None:
    """Return the Wall Panel's layout, or None if there isn't one that can be used."""
    # Home Assistant's own Store renames a file it can't read, and this file isn't ours.
    path = hass.config.path(STORAGE_DIR, _KEY)
    try:
        saved = await hass.async_add_executor_job(load_json, path, None)
        if saved is None:
            _LOGGER.info("There is no Wall Panel layout to copy")
            return None
        if saved["version"] > _VERSION:
            raise ValueError("it was saved by a newer Wall Panel")
        # The first files had no revision around the layout.
        layout = check_layout(upgrade_layout(saved["data"].get("layout", saved["data"])))
    except (HomeAssistantError, AttributeError, KeyError, TypeError, ValueError) as err:
        _LOGGER.warning(
            "The Wall Panel layout can't be used, so the house pages start empty. "
            "Its file has not been changed: %s",
            err,
        )
        return None
    _LOGGER.info("Copied the layout from Wall Panel")
    return layout
