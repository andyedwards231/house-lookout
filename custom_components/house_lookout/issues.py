"""What Home Assistant's own Repairs page says about Lookout."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)

from .const import DOMAIN
from .layout import resolve_ref
from .settings import Settings, links, ref_key, ref_name

if TYPE_CHECKING:
    from .lookout import Lookout

_FOR_GOOD = 3600  # Seconds. Integrations can take a while to bring their devices back.
_ALL = ("damaged_settings", "missing_devices", "nobody_can_turn_off", "not_started")


class Missing:
    """Notices chosen devices that are no longer in Home Assistant."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Prepare."""
        self._hass = hass
        self._since: dict[str, float] = {}
        self.names: list[str] = []

    @callback
    def check(self, settings: Settings, now: float) -> bool:
        """Look again. Return whether the answer changed."""
        if not self._hass.is_running:
            return False
        gone: dict[str, str] = {}
        for link in links(settings):
            if resolve_ref(self._hass, link.ref)[1]:
                gone[ref_key(link.ref)] = ref_name(self._hass, link.ref)
        devices = dr.async_get(self._hass)
        for phone in [
            *settings["night"]["phones"],
            *settings["away"]["phones"],
            *settings["backup"],
        ]:
            if devices.async_get(phone) is None:
                gone[phone] = "A phone"
        self._since = {key: self._since.get(key, now) for key in gone}
        names = [name for key, name in gone.items() if now - self._since[key] >= _FOR_GOOD]
        names = sorted(set(names))
        changed, self.names = names != self.names, names
        return changed


async def async_nobody_else(lookout: Lookout) -> bool:
    """Whether every administrator's account belongs to a wall tablet, so all need the code."""
    return not any(
        user.is_active
        and user.is_admin
        and not user.system_generated
        and not lookout.is_tablet(user)
        for user in await lookout.hass.auth.async_get_users()
    )


async def async_refresh(lookout: Lookout) -> None:
    """Bring Repairs up to date."""
    hass = lookout.hass
    stuck = lookout.settings["finished"] and not lookout.code.is_set
    names = lookout.missing.names
    _set(hass, "damaged_settings", bool(lookout.store.damaged), IssueSeverity.ERROR)
    _set(hass, "missing_devices", bool(names), IssueSeverity.WARNING, names=", ".join(names))
    nobody = stuck and await async_nobody_else(lookout)
    _set(hass, "nobody_can_turn_off", nobody, IssueSeverity.ERROR)
    _set(hass, "not_started", False, IssueSeverity.ERROR)


@callback
def async_not_started(hass: HomeAssistant) -> None:
    """Say that nothing is guarded, because security couldn't start."""
    _set(hass, "not_started", True, IssueSeverity.CRITICAL)


@callback
def async_forget(hass: HomeAssistant) -> None:
    """Take everything away again."""
    for issue in _ALL:
        async_delete_issue(hass, DOMAIN, issue)


@callback
def _set(
    hass: HomeAssistant, issue: str, there: bool, severity: IssueSeverity, **words: Any
) -> None:
    if not there:
        async_delete_issue(hass, DOMAIN, issue)
        return
    async_create_issue(
        hass,
        DOMAIN,
        issue,
        is_fixable=False,
        severity=severity,
        translation_key=issue,
        translation_placeholders=words or None,
    )
