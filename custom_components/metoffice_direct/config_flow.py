"""Set up, change and replace the DataHub API keys from the Home Assistant interface.

Keys are kept in the config entry, which Home Assistant stores privately. They are
never copied into entity attributes, service responses or logs.
"""

from homeassistant import config_entries

from .const import DOMAIN
from .keys import KEY_FIELDS, clean_key, keys_schema

NAME = "Met Office Direct"


def entered_keys(user_input):
    """The keys the person filled in, trimmed. Blank fields are left out."""
    return {name: clean_key(user_input.get(name)) for name in KEY_FIELDS if user_input.get(name)}


class MetOfficeDirectFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            keys = entered_keys(user_input)
            if keys.get("global_spot_key") and all(keys.values()):
                return self.async_create_entry(title=NAME, data=keys)
            errors["base"] = "invalid_key"
        return self.async_show_form(
            step_id="user", data_schema=keys_schema(require_forecast=True), errors=errors
        )

    async def async_step_import(self, import_data):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=NAME, data={})

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._replace_keys("reauth_confirm", "reauth_successful", user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self._replace_keys("reconfigure", "reconfigure_successful", user_input)

    async def _replace_keys(self, step_id, reason, user_input):
        entry = (
            self._get_reauth_entry()
            if self.source == config_entries.SOURCE_REAUTH
            else self._get_reconfigure_entry()
        )
        errors = {}
        if user_input is not None:
            keys = entered_keys(user_input)
            if keys and all(keys.values()):
                # Fields left blank keep the key already stored.
                return self.async_update_reload_and_abort(entry, data_updates=keys, reason=reason)
            errors["base"] = "invalid_key"
        return self.async_show_form(
            step_id=step_id, data_schema=keys_schema(require_forecast=False), errors=errors
        )
