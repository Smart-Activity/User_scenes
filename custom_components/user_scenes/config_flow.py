"""Configure areas and grant access to signed-in Home Assistant users."""

import probatio

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import AREAS, DEFAULT_SLOTS, DOMAIN, LABELS, MAX_SLOTS, SLOTS, TITLE, USERS


async def _schema(hass, current):
    users = await hass.auth.async_get_users()
    choices = [
        {"value": user.id, "label": f"{user.name or user.id} ({user.id[:8]})"}
        for user in users
        if user.is_active and not user.system_generated and not user.is_admin
    ]
    choices.sort(key=lambda choice: choice["label"].casefold())
    available = {choice["value"] for choice in choices}

    return probatio.Schema(
        {
            probatio.Required(AREAS, default=current.get(AREAS, [])):
                selector.AreaSelector({"multiple": True}),
            probatio.Required(SLOTS, default=current.get(SLOTS, DEFAULT_SLOTS)):
                selector.NumberSelector(
                    {"min": 1, "max": MAX_SLOTS, "step": 1, "mode": "box"}
                ),
            probatio.Optional(LABELS, default=current.get(LABELS, [])):
                selector.LabelSelector({"multiple": True}),
            probatio.Optional(
                USERS, default=[user for user in current.get(USERS, []) if user in available]
            ): selector.SelectSelector({"options": choices, "multiple": True}),
        }
    )


def _errors(data):
    if not data[AREAS]:
        return {"base": "select_areas"}
    if not 1 <= data[SLOTS] <= MAX_SLOTS or data[SLOTS] != int(data[SLOTS]):
        return {"base": "invalid_slots"}
    return {}


class UserScenesConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Offer one configuration entry per installation."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(title=TITLE, data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=await _schema(self.hass, user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return UserScenesOptionsFlow()


class UserScenesOptionsFlow(config_entries.OptionsFlowWithReload):
    """Update the configuration without modifying stored scenes."""

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(title="", data=user_input)
        current = user_input or (self.config_entry.data | self.config_entry.options)
        return self.async_show_form(
            step_id="init", data_schema=await _schema(self.hass, current), errors=errors
        )
