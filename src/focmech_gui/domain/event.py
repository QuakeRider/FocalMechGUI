from __future__ import annotations

from dataclasses import dataclass
from obspy import UTCDateTime


@dataclass(frozen=True)
class Event:
    event_id: str
    public_id: str
    origin_time_utc: UTCDateTime
    latitude: float
    longitude: float
    depth_km: float
    horz_uncert_km: float | None = None
    vert_uncert_km: float | None = None
