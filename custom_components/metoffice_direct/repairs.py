"""A repair that asks for a working DataHub API key when the current one is rejected."""

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .const import PRODUCT_NAMES
from .keys import clean_key, clear_key_issue, single_key_schema


class ApiKeyRepairFlow(RepairsFlow):
    def __init__(self, entry_id, product):
        self._entry_id = entry_id
        self._product = product

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            key = clean_key(user_input.get("api_key"))
            entry = self.hass.config_entries.async_get_entry(self._entry_id)
            if key and entry is not None:
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, f"{self._product}_key": key}
                )
                clear_key_issue(self.hass, self._product)
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_create_entry(data={})
            errors["api_key"] = "invalid_key"
        return self.async_show_form(
            step_id="confirm",
            data_schema=single_key_schema(),
            errors=errors,
            description_placeholders={"product": PRODUCT_NAMES.get(self._product, self._product)},
        )


async def async_create_fix_flow(hass: HomeAssistant, issue_id, data):
    return ApiKeyRepairFlow(data["entry_id"], data["product"])
