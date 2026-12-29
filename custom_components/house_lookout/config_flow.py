"""Add House Lookout. There is nothing to fill in: everything is chosen on its page."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class HouseLookoutConfigFlow(ConfigFlow, domain=DOMAIN):
    """One question: add it or not."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask before adding the page to the sidebar."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Lookout", data={})
