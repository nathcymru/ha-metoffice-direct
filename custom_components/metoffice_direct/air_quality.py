"""Daily Air Quality Index from the public UK-AIR feeds (no key needed).

Two sources, both published by Defra:
* the five-day forecast feed, one item per named place with an index of 1 to 10 per day;
* the monitoring network's timeseries service, for current readings at the nearest stations.
Thresholds are the published Daily Air Quality Index bands (µg/m³).
"""

import html
import math
import re
from datetime import timedelta
from xml.etree.ElementTree import fromstring

FORECAST_URL = "https://uk-air.defra.gov.uk/assets/rss/forecast.xml"
SOS_URL = "https://uk-air.defra.gov.uk/sos-ukair/api/v1"
MAX_STATION_KM = 60
# pollutant: (phenomenon id, upper bound of index 1..9, averaging hours)
POLLUTANTS = {
    "pm25": ("6001", (11, 23, 35, 41, 47, 53, 58, 64, 70), 24),
    "pm10": ("5", (16, 33, 50, 58, 66, 75, 83, 91, 100), 24),
    "no2": ("8", (67, 134, 200, 267, 334, 400, 467, 534, 600), 1),
    "o3": ("7", (33, 66, 100, 120, 140, 160, 187, 213, 240), 8),
    "so2": ("1", (88, 177, 266, 354, 443, 532, 710, 887, 1064), 1),
}
NAMES = {
    "pm25": "Fine particles (PM2.5)",
    "pm10": "Particles (PM10)",
    "no2": "Nitrogen dioxide",
    "o3": "Ozone",
    "so2": "Sulphur dioxide",
}


def band(index):
    return (
        "Low" if index <= 3 else "Moderate" if index <= 6 else "High" if index <= 9 else "Very high"
    )


def index_for(pollutant, value):
    """Index 1 to 10 for one pollutant, from the published band edges."""
    for number, upper in enumerate(POLLUTANTS[pollutant][1], start=1):
        if round(value) <= upper:
            return number
    return 10


def distance_km(lat, lon, other_lat, other_lon):
    dy = (other_lat - lat) * 111.0
    dx = (other_lon - lon) * 111.0 * math.cos(math.radians(lat))
    return math.hypot(dx, dy)


def _degrees(text):
    """Convert 53°10'1.08"N style text to signed degrees."""
    values = []
    for deg, minutes, seconds, hemisphere in re.findall(
        r"(\d+)°(\d+)´([\d.]+)\"([NSEW])", html.unescape(text)
    ):
        value = int(deg) + int(minutes) / 60 + float(seconds) / 3600
        values.append(-value if hemisphere in "SW" else value)
    return values


def nearest_forecast(feed_text, lat, lon):
    """Nearest named place in the forecast feed, with its daily index values."""
    if "<!DOCTYPE" in feed_text.upper() or "<!ENTITY" in feed_text.upper():
        raise ValueError("Forecast feed cannot contain document declarations")
    best = None
    for item in fromstring(feed_text).iter("item"):
        title = item.findtext("title") or ""
        description = item.findtext("description") or ""
        parts = re.split(r"<br\s*/?>", description)
        coords = _degrees(parts[0])
        days = re.findall(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun): (\d+)", parts[-1])
        if len(coords) != 2 or not days:
            continue
        distance = distance_km(lat, lon, coords[0], coords[1])
        if best is None or distance < best[0]:
            best = (distance, title, days, item.findtext("pubDate"))
    if best is None:
        raise ValueError("No usable forecast items")
    distance, title, days, published = best
    return {
        "place": title.title(),
        "distance_km": round(distance, 1),
        "published": published,
        "days": [
            {"day": day, "index": int(value), "band": band(int(value))} for day, value in days
        ],
    }


def nearest_series(timeseries, lat, lon):
    """Nearest monitoring timeseries for each of the five pollutants."""
    found = {}
    for series in timeseries:
        geometry = (series.get("station") or {}).get("geometry")
        phenomenon = str(((series.get("parameters") or {}).get("phenomenon") or {}).get("id"))
        if not geometry:
            continue
        for pollutant, (phenomenon_id, _bounds, _hours) in POLLUTANTS.items():
            if phenomenon != phenomenon_id:
                continue
            coords = geometry["coordinates"]
            distance = distance_km(lat, lon, coords[0], coords[1])
            current = found.get(pollutant)
            if distance <= MAX_STATION_KM and (current is None or distance < current["distance"]):
                found[pollutant] = {
                    "id": series["id"],
                    "distance": distance,
                    "station": series["station"]["properties"]["label"].split("-")[0],
                    "last": series.get("lastValue") or {},
                }
    return found


def running_mean(values, hours):
    """Mean of the last `hours` valid hourly values; needs at least 75% of them."""
    valid = [v["value"] for v in values if v.get("value") is not None and v["value"] >= 0]
    window = valid[-hours:]
    if hours > 1 and len(window) < math.ceil(hours * 0.75):
        return None
    return sum(window) / len(window) if window else None


def summarise(readings):
    """Overall index is the highest of the pollutant indices."""
    pollutants = []
    for pollutant, data in readings.items():
        if data["value"] is None:
            continue
        index = index_for(pollutant, data["value"])
        pollutants.append(
            {
                "pollutant": pollutant,
                "name": NAMES[pollutant],
                "value": round(data["value"], 1),
                "unit": "µg/m³",
                "index": index,
                "band": band(index),
                "station": data["station"],
            }
        )
    if not pollutants:
        return None
    overall = max(p["index"] for p in pollutants)
    return {"index": overall, "band": band(overall), "pollutants": pollutants}


def window_for(hours, now):
    end = now.replace(minute=0, second=0, microsecond=0)
    return f"PT{hours}H/{(end + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ')}"
