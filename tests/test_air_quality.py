"""Synthetic records for the Daily Air Quality Index helpers."""

from custom_components.metoffice_direct.air_quality import (
    index_for,
    nearest_forecast,
    nearest_series,
    running_mean,
    summarise,
)

FEED = """<?xml version="1.0"?><rss><channel>
<item><title>FAR AWAY</title><description><![CDATA[Location: 50&deg;57&acute;1.08&quot;N    1&deg;21&acute;24.12&quot;W <br />index levels are forecast to be  <br />Tue: 9 Wed: 9 ]]></description></item>
<item><title>NEAR PLACE</title><description><![CDATA[Location: 53&deg;10&acute;0.00&quot;N    3&deg;8&acute;24.00&quot;W <br />index levels are forecast to be  <br />Tue: 3 Wed: 2 ]]></description></item>
</channel></rss>"""


def test_nearest_forecast_ignores_the_location_digits():
    result = nearest_forecast(FEED, 53.17, -3.14)
    assert result["place"] == "Near Place"
    assert [d["index"] for d in result["days"]] == [3, 2]


def test_index_edges():
    assert index_for("pm25", 11) == 1
    assert index_for("pm25", 12) == 2
    assert index_for("o3", 241) == 10


def test_running_mean_needs_enough_values():
    assert running_mean([{"value": 4}] * 3, 24) is None
    assert running_mean([{"value": 4}] * 20 + [{"value": -99}], 24) == 4


def test_nearest_series_and_summary():
    series = [
        {
            "id": "1",
            "station": {
                "properties": {"label": "Near-Ozone (air)"},
                "geometry": {"coordinates": [53.2, -3.1]},
            },
            "parameters": {"phenomenon": {"id": "7"}},
        },
        {
            "id": "2",
            "station": {
                "properties": {"label": "Far-Ozone (air)"},
                "geometry": {"coordinates": [51.0, -1.0]},
            },
            "parameters": {"phenomenon": {"id": "7"}},
        },
    ]
    assert nearest_series(series, 53.17, -3.14)["o3"]["id"] == "1"
    summary = summarise(
        {"o3": {"value": 110, "station": "Near"}, "pm25": {"value": 3, "station": "Near"}}
    )
    assert summary["index"] == 4 and summary["band"] == "Moderate"
