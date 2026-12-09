from __future__ import annotations

from dataclasses import dataclass

from obspy.core.utcdatetime import UTCDateTime
from obspy.geodetics.base import kilometers2degrees

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.services.fdsn_client import make_fdsn_client, station_query_options


@dataclass(frozen=True)
class StationDiscoveryConfig:
    base_url: str = "https://service.earthscope.org"
    radius_km: float = 100.0
    start_pad_s: float = 3600.0
    end_pad_s: float = 3600.0
    channel_families: set[str] | None = None
    # Ignored for EarthScope, which no longer supports matchtimeseries.
    match_timeseries: bool = True
    include_restricted: bool = True


def discover_station_channels(
    event: Event,
    config: StationDiscoveryConfig,
    user: str | None = None,
    password: str | None = None,
) -> list[StationChannel]:
    """Discover station channels near event.

    Uses Station service with level=response to support response removal.
    """
    client = make_fdsn_client(config.base_url, user=user, password=password)

    t0 = UTCDateTime(event.origin_time_utc) - config.start_pad_s
    t1 = UTCDateTime(event.origin_time_utc) + config.end_pad_s

    inv = client.get_stations(
        latitude=event.latitude,
        longitude=event.longitude,
        maxradius=kilometers2degrees(config.radius_km),
        starttime=t0,
        endtime=t1,
        level="response",
        includerestricted=config.include_restricted,
        **station_query_options(config.base_url, config.match_timeseries),
    )

    out: list[StationChannel] = []
    for net in inv:
        for sta in net:
            for cha in sta:
                loc = (cha.location_code or "").strip()
                chan = (cha.code or "").strip()
                family = chan[:2]
                if config.channel_families and family not in config.channel_families:
                    continue
                out.append(
                    StationChannel(
                        network=(net.code or "").strip(),
                        station=(sta.code or "").strip(),
                        location=loc,
                        channel=chan,
                        latitude=float(cha.latitude),
                        longitude=float(cha.longitude),
                        elevation_m=float(cha.elevation),
                    )
                )

    # Deduplicate by net.sta.loc.chan
    uniq: dict[str, StationChannel] = {sc.seed_id: sc for sc in out}
    return sorted(
        uniq.values(), key=lambda x: (x.network, x.station, x.channel, x.location)
    )
