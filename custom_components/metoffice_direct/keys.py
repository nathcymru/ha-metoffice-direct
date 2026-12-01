"""API keys entered in Settings: validation, the form, and the repair when one is rejected."""

import probatio as vol
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import selector

from .const import DOMAIN, ISSUE_API_KEY_REJECTED, PRODUCT_NAMES, ROOTS

KEY_FIELDS = tuple(f"{product}_key" for product in ROOTS)

# Password type masks the field and stops browsers offering to save it.
PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD, autocomplete="off")
)


def clean_key(value):
    """Return the key without stray spaces from pasting, or None when it cannot be a key."""
    key = str(value or "").strip()
    return key if key and not any(ch.isspace() for ch in key) else None


def keys_schema(*, require_forecast):
    """The form: the site-specific forecast key is required on first setup, the rest are optional."""
    fields = {}
    for name in KEY_FIELDS:
        marker = vol.Required if require_forecast and name == "global_spot_key" else vol.Optional
        fields[marker(name)] = PASSWORD
    return vol.Schema(fields)


def single_key_schema():
    return vol.Schema({vol.Required("api_key"): PASSWORD})


def issue_id(product):
    return f"{ISSUE_API_KEY_REJECTED}_{product}"


def raise_key_issue(hass, entry, product):
    """Tell the person, on the Repairs page, that this key must be replaced."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(product),
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_API_KEY_REJECTED,
        translation_placeholders={"product": PRODUCT_NAMES.get(product, product)},
        data={"entry_id": entry.entry_id, "product": product},
    )


def clear_key_issue(hass, product):
    ir.async_delete_issue(hass, DOMAIN, issue_id(product))
