from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StationChannel:
    network: str
    station: str
    location: str
    channel: str
    latitude: float
    longitude: float
    elevation_m: float

    @property
    def channel_family(self) -> str:
        return (self.channel or "")[:2]

    @property
    def seed_id(self) -> str:
        loc = self.location or ""
        return f"{self.network}.{self.station}.{loc}.{self.channel}"
