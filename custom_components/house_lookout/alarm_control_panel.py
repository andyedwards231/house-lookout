"""Lookout as an alarm control panel, for automations and other dashboards."""

from __future__ import annotations

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .engine.types import Level, Mode
from .entity import LookoutEntity
from .lookout import LOOKOUT, Lookout, Refused

# Nobody is known here, so everyone shares the wait after wrong codes.
_ACCOUNT = "alarm_control_panel"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the panel."""
    add([Panel(hass.data[LOOKOUT])])


class Panel(LookoutEntity, AlarmControlPanelEntity):
    """Turning on needs no code. Turning off, or from Away to Night, always does."""

    _attr_name = None
    _attr_code_arm_required = False
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_AWAY | AlarmControlPanelEntityFeature.ARM_NIGHT
    )

    def __init__(self, lookout: Lookout) -> None:
        """Prepare."""
        super().__init__(lookout, "panel")

    @callback
    def read(self) -> None:
        """Work out the state."""
        view = self.lookout.view()
        self._attr_code_format = CodeFormat.NUMBER if self.lookout.code.is_set else None
        if view["mode"] == Mode.OFF:
            state = AlarmControlPanelState.DISARMED
        elif view["level"] == Level.BREAK_IN:
            state = AlarmControlPanelState.TRIGGERED
        elif view["level"] in (Level.ENTRY, Level.WARNING):
            state = AlarmControlPanelState.PENDING
        elif view["mode"] == Mode.NIGHT:
            state = AlarmControlPanelState.ARMED_NIGHT
        elif view["inside"] == "waiting":
            state = AlarmControlPanelState.ARMING
        else:
            state = AlarmControlPanelState.ARMED_AWAY
        self._attr_alarm_state = state

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        """Turn off."""
        await self._change(Mode.OFF, code)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        """Turn on Night."""
        await self._change(Mode.NIGHT, code)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        """Turn on Away."""
        await self._change(Mode.AWAY, code)

    async def _change(self, mode: Mode, code: str | None) -> None:
        user_id = self._context.user_id if self._context else None
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        by = (user and user.name) or ""
        before, self._attr_changed_by = self._attr_changed_by, by or None
        try:
            await self.lookout.async_change_mode_with_code(_ACCOUNT, by, mode, code)
        except Refused as err:
            self._attr_changed_by = before
            raise ServiceValidationError(str(err)) from err
