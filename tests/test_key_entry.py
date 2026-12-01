"""API keys are entered in Settings, masked, trimmed and never left blank."""

from custom_components.metoffice_direct.api import AuthError, ProviderError
from custom_components.metoffice_direct.config_flow import entered_keys
from custom_components.metoffice_direct.const import KIND_PRODUCT, ROOTS
from custom_components.metoffice_direct.keys import KEY_FIELDS, clean_key, keys_schema


def test_clean_key_trims_pasted_spaces_and_rejects_blanks():
    assert clean_key("  abc123  ") == "abc123"
    assert clean_key("") is None
    assert clean_key(None) is None
    assert clean_key("two words") is None


def test_every_product_has_a_key_field():
    assert KEY_FIELDS == tuple(f"{product}_key" for product in ROOTS)


def test_only_the_forecast_key_is_required_on_first_setup():
    required = {
        str(marker)
        for marker in keys_schema(require_forecast=True).schema
        if marker.__class__.__name__ == "Required"
    }
    assert required == {"global_spot_key"}


def test_blank_fields_are_left_out_and_values_trimmed():
    assert entered_keys({"global_spot_key": " k1 ", "bpf_key": ""}) == {"global_spot_key": "k1"}


def test_a_rejected_key_names_its_product():
    err = AuthError("bpf: authorization rejected (401)", "bpf")
    assert isinstance(err, ProviderError)
    assert err.product == "bpf"


def test_every_coordinator_kind_maps_to_a_known_product():
    assert set(KIND_PRODUCT.values()) <= set(ROOTS)
