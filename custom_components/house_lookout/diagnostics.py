"""What helps to find a fault, with nothing that says whose home it is."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .layout import find_entry
from .lookout import LOOKOUT
from .settings import links


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Only counts, choices from fixed lists, and times."""
    if (lookout := hass.data.get(LOOKOUT)) is None:
        return {"running": False}
    settings, view = lookout.settings, lookout.view()
    registry = er.async_get(hass)
    platforms = [
        (found.platform if (found := find_entry(registry, link.ref)) else "not registered")
        for link in links(settings)
    ]
    plain = ("finished", "away_on", "entry_seconds", "preset", "first", "second", "signs")
    plain += ("movers", "siren_minutes", "car_reminder", "history_days")
    return {
        "running": True,
        "settings": {
            **{key: settings[key] for key in plain},
            "revision": lookout.store.revision,
            "damaged": bool(lookout.store.damaged),
            "night_on": settings["night_on"]["how"],
            "practice": settings["practice"],
            "ai": settings["ai"]["on"],
            "code_set": lookout.code.is_set,
            "areas": Counter(area["kind"] for area in settings["areas"]),
            "links": Counter(link.use for link in links(settings)),
            "platforms": Counter(platforms),
            "phones": {mode: len(settings[mode]["phones"]) for mode in ("night", "away")},
            "people": len(settings["people"]),
            "tablets": len(settings["tablets"]),
            "scripts": sorted(step for step, ref in settings["scripts"].items() if ref),
        },
        "now": {
            **{key: view[key] for key in ("mode", "level", "since", "inside", "hold_until")},
            "practice_until": view["practice_until"],
            "sirens": view["sirens"] is not None,
            "area_states": Counter(area["state"] for area in view["areas"]),
            "devices": lookout.watch.devices,
            "failed_devices": len(lookout.failed),
            "missing_devices": len(lookout.missing.names),
            "problems": len(lookout.problems()),
            "homes": Counter(str(person["home"]) for person in lookout.presence.people()),
            "wakes_in": (wake - lookout.now()) if (wake := lookout.engine.wake_at()) else None,
        },
    }
