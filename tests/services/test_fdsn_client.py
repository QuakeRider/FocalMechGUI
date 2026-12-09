from __future__ import annotations

import pytest
from obspy.core.inventory import Inventory
from obspy.core.utcdatetime import UTCDateTime

from focmech_gui.domain.event import Event
from focmech_gui.services import station_discovery
from focmech_gui.services.fdsn_client import is_earthscope, station_query_options


@pytest.mark.parametrize(
    "base_url",
    [
        "https://service.earthscope.org",
        "http://service.earthscope.org",
        "https://service.iris.edu",
        "EARTHSCOPE",
        "IRIS",
        "",
    ],
)
def test_earthscope_never_gets_matchtimeseries(base_url: str) -> None:
    assert is_earthscope(base_url)
    assert station_query_options(base_url, True) == {}


@pytest.mark.parametrize(
    "base_url", ["https://service.scedc.caltech.edu", "https://geofon.gfz.de"]
)
def test_other_providers_keep_matchtimeseries(base_url: str) -> None:
    assert not is_earthscope(base_url)
    assert station_query_options(base_url, True) == {"matchtimeseries": True}
    assert station_query_options(base_url, False) == {}


@pytest.mark.parametrize(
    ("base_url", "expect_mts"),
    [("https://service.earthscope.org", False), ("https://service.scedc.caltech.edu", True)],
)
def test_discover_station_channels_query_params(monkeypatch, base_url, expect_mts) -> None:
    calls: list[dict] = []

    class FakeClient:
        def get_stations(self, **kwargs):
            calls.append(kwargs)
            return Inventory(networks=[], source="test")

    monkeypatch.setattr(
        station_discovery, "make_fdsn_client", lambda *a, **k: FakeClient()
    )
    ev = Event(
        event_id="e1",
        public_id="e1",
        origin_time_utc=UTCDateTime("2024-01-22T05:45:13.42Z"),
        latitude=15.6,
        longitude=-88.8,
        depth_km=10.0,
    )

    cfg = station_discovery.StationDiscoveryConfig(base_url=base_url)
    assert station_discovery.discover_station_channels(ev, cfg) == []
    (kw,) = calls
    assert ("matchtimeseries" in kw) is expect_mts
    assert "includeavailability" not in kw
    assert kw["level"] == "response"
