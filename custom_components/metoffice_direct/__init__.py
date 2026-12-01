"""Direct Met Office DataHub access; API keys are set in Settings."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta

import aiohttp
import probatio as vol
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ConfigEntryAuthFailed, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.reload import async_integration_yaml_config

from . import air_quality
from .api import Client, StateStore, utcnow
from .capabilities import register_capability_action
from .const import DOMAIN, KIND_PRODUCT, ROOTS
from .coordinator import ProviderCoordinator
from .maps import MapCoordinator, MapImageView
from .model import spot_series, timestamp, warning_geometries

PLATFORMS = [Platform.WEATHER, Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional(DOMAIN): vol.Schema(
            {
                vol.Optional("global_spot_key"): cv.string,
                **{
                    vol.Optional(f"{product}_key"): cv.string
                    for product in ROOTS
                    if product != "global_spot"
                },
                vol.Optional("latitude"): cv.latitude,
                vol.Optional("longitude"): cv.longitude,
                vol.Optional("warning_regions", default=[]): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("map_order_id"): cv.string,
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


@dataclass
class Runtime:
    client: Client
    coordinators: dict[str, ProviderCoordinator | MapCoordinator]


def register_forecast_series_action(hass):
    """Expose every point-forecast field for the hourly, three-hourly and daily series.

    The weather entity is limited to the fields Home Assistant defines, which leaves
    out visibility and the three-hourly series that the provider supplies.
    """
    if hass.services.has_service(DOMAIN, "get_forecast_series"):
        return

    async def get_series(call):
        runtime = hass.data.get(DOMAIN, {}).get("runtime")
        interval = call.data["interval"]
        coordinator = runtime.coordinators.get(interval) if runtime else None
        if coordinator is None:
            raise ServiceValidationError("The Met Office forecast is not configured")
        data = coordinator.data if coordinator.fresh else None
        run = timestamp((data or {}).get("model_run"))
        if not data:
            return {"available": False, "interval": interval, "forecast": []}
        return {
            "available": True,
            "interval": interval,
            "model_run": run.isoformat() if run else None,
            "fetched_at": data.get("fetched_at"),
            "units": {
                "temperature": "°C",
                "speed": "m/s",
                "pressure": "Pa",
                "visibility": "m",
                "humidity": "%",
                "precipitation": "mm",
            },
            "forecast": spot_series(
                data, utcnow(), floor_to="day" if interval == "daily" else "hour"
            ),
        }

    hass.services.async_register(
        DOMAIN,
        "get_forecast_series",
        get_series,
        vol.Schema(
            {
                vol.Optional("interval", default="three_hourly"): vol.In(
                    ["hourly", "three_hourly", "daily"]
                )
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )


def register_long_range_action(hass):
    """Expose the daily percentile series for the outlook beyond the point forecast."""
    if hass.services.has_service(DOMAIN, "get_long_range"):
        return

    async def get_long_range(call):
        runtime = hass.data.get(DOMAIN, {}).get("runtime")
        coordinator = runtime.coordinators.get("long_range") if runtime else None
        if coordinator is None:
            raise ServiceValidationError("The probabilistic forecast is not configured")
        data = coordinator.data if coordinator.fresh else None
        if not data:
            return {"available": False, "series": {}}
        return {
            "available": True,
            "model_run": data.get("model_run"),
            "fetched_at": data.get("fetched_at"),
            "series": data.get("series", {}),
        }

    hass.services.async_register(
        DOMAIN, "get_long_range", get_long_range, supports_response=SupportsResponse.ONLY
    )


def register_warning_areas_action(hass):
    """Expose the outline of each warning in force or due for the home location."""
    if hass.services.has_service(DOMAIN, "get_warning_areas"):
        return

    async def get_warning_areas(call):
        runtime = hass.data.get(DOMAIN, {}).get("runtime")
        coordinator = runtime.coordinators.get("warnings") if runtime else None
        if coordinator is None:
            raise ServiceValidationError("Warnings are not configured")
        summary = coordinator.warnings()
        if summary is None:
            return {"available": False, "areas": {}}
        outlines = warning_geometries(
            coordinator.data["payload"], [item["id"] for item in summary["warnings"]]
        )
        return {
            "available": True,
            "home": {"latitude": hass.config.latitude, "longitude": hass.config.longitude},
            "areas": outlines,
        }

    hass.services.async_register(
        DOMAIN, "get_warning_areas", get_warning_areas, supports_response=SupportsResponse.ONLY
    )


def register_air_quality_action(hass):
    """Expose the Daily Air Quality Index for the home location from the public UK-AIR feeds."""
    if hass.services.has_service(DOMAIN, "get_air_quality"):
        return

    async def get_air_quality(call):
        cache = hass.data.setdefault(DOMAIN, {}).setdefault("air_quality", {})
        now = utcnow()
        if cache.get("at") and now - cache["at"] < timedelta(minutes=30):
            return cache["result"]
        lat, lon = hass.config.latitude, hass.config.longitude
        session = async_get_clientsession(hass)
        result = {"available": False}
        try:
            timeout = aiohttp.ClientTimeout(total=40)
            async with session.get(air_quality.FORECAST_URL, timeout=timeout) as response:
                response.raise_for_status()
                forecast = air_quality.nearest_forecast(await response.text(), lat, lon)
            readings = {}
            async with session.get(
                air_quality.SOS_URL + "/timeseries", params={"expanded": "true"}, timeout=timeout
            ) as response:
                response.raise_for_status()
                found = air_quality.nearest_series(await response.json(), lat, lon)
            for pollutant, series in found.items():
                hours = air_quality.POLLUTANTS[pollutant][2]
                async with session.get(
                    f"{air_quality.SOS_URL}/timeseries/{series['id']}/getData",
                    params={"timespan": air_quality.window_for(max(hours, 6), now)},
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    values = (await response.json()).get("values", [])
                readings[pollutant] = {
                    "value": air_quality.running_mean(values, hours),
                    "station": series["station"],
                }
            result = {
                "available": True,
                "fetched_at": now.isoformat(),
                "forecast": forecast,
                "current": air_quality.summarise(readings),
            }
        except aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError:
            if cache.get("result", {}).get("available"):
                return cache["result"]
            return result
        cache["at"], cache["result"] = now, result
        return result

    hass.services.async_register(
        DOMAIN, "get_air_quality", get_air_quality, supports_response=SupportsResponse.ONLY
    )


async def async_setup(hass, config):
    register_capability_action(hass)
    register_forecast_series_action(hass)
    register_long_range_action(hass)
    register_air_quality_action(hass)
    register_warning_areas_action(hass)
    data = hass.data.setdefault(DOMAIN, {})
    if not data.get("view_registered"):
        hass.http.register_view(MapImageView())
        data["view_registered"] = True
    if DOMAIN in config:
        # Only non-secret metadata enters the config-entry import flow.
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data={"name": "Met Office Direct"}
            )
        )
    return True


async def async_setup_entry(hass, entry: ConfigEntry):
    yaml = await async_integration_yaml_config(hass, DOMAIN)
    # Location, regions and the map order can still come from YAML; keys come from Settings.
    config = dict(yaml[DOMAIN]) if yaml and DOMAIN in yaml else {"warning_regions": []}
    config.setdefault("warning_regions", [])
    config.setdefault("latitude", hass.config.latitude)
    config.setdefault("longitude", hass.config.longitude)
    # A key set in Settings wins; keys in YAML secrets keep working for older setups.
    keys = {}
    for product in ROOTS:
        name = f"{product}_key"
        yaml_key = config.pop(name, None)
        key = entry.data.get(name) or yaml_key
        if key:
            keys[product] = key
    if not keys.get("global_spot"):
        raise ConfigEntryAuthFailed("The site-specific forecast API key is not set")
    store = StateStore(hass)
    await store.load()
    # A replaced key is tried at once rather than after the old key's retry wait.
    for product, key in keys.items():
        kinds = [kind for kind, owner in KIND_PRODUCT.items() if owner == product]
        await store.use_key(product, key, kinds)
    location = [config["latitude"], config["longitude"], config["warning_regions"]]
    if store.cache("configured_location") != location:
        # Preserve request counters across a location change, discard old location data.
        store.data["cache"] = {}
        await store.save_cache("configured_location", location)
    client = Client(async_get_clientsession(hass), store, keys)
    kinds = ["hourly", "daily", "three_hourly"]
    kinds.extend(product for product in ("warnings", "observations", "bpf") if product in keys)
    if "bpf" in keys:
        kinds.append("long_range")
    coordinators = {kind: ProviderCoordinator(hass, entry, client, kind, config) for kind in kinds}
    if "map_images" in keys:
        maps = MapCoordinator(hass, entry, client, config)
        await maps.load_cache()
        coordinators["map_images"] = maps
    entry.runtime_data = Runtime(client, coordinators)
    # A failed optional API does not disable working forecasts or other products.
    # async_refresh retains unavailable entities for honest status and later recovery.
    try:
        await asyncio.gather(
            *(
                coordinator.async_refresh()
                for kind, coordinator in coordinators.items()
                if kind != "map_images"
            )
        )
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await asyncio.gather(
            *(coordinator.async_shutdown() for coordinator in coordinators.values())
        )
        raise
    hass.data.setdefault(DOMAIN, {})["runtime"] = entry.runtime_data
    if "map_images" in coordinators:
        # Metadata and PNGs share a paced quota: optional playback must not delay weather.
        entry.async_create_background_task(
            hass, coordinators["map_images"].async_refresh(), "Met Office map initial refresh"
        )
    return True


async def async_unload_entry(hass, entry):
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop("runtime", None)
    return unloaded
