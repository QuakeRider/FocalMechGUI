from __future__ import annotations

from dataclasses import dataclass
from obspy import UTCDateTime
from functools import lru_cache

from obspy.geodetics import locations2degrees
from obspy.taup import TauPyModel

from focmech_gui.domain.event import Event
from focmech_gui.services.tt_models import DEFAULT_TT_MODEL


@dataclass(frozen=True)
class PredictedArrivals:
    p_time_utc: UTCDateTime | None
    s_time_utc: UTCDateTime | None
    distance_deg: float
    p_phase: str | None = None
    s_phase: str | None = None


@lru_cache(maxsize=4)
def _model(model_name: str) -> TauPyModel:
    # TauPyModel initialization is relatively expensive; cache a few models.
    return TauPyModel(model=model_name)


def predict_p_s_arrivals(
    event: Event,
    station_lat: float,
    station_lon: float,
    model_name: str = DEFAULT_TT_MODEL,
    phase_mode: str = "direct",
) -> PredictedArrivals:
    """Predict first-arrival P and S times for a station.

    Uses 1-D TauP travel times on a spherical Earth.
    """
    dist_deg = float(
        locations2degrees(event.latitude, event.longitude, station_lat, station_lon)
    )
    mdl = _model(model_name)
    # Include upgoing phases (p/s). For regional work, also consider Pg/Pn/Sg/Sn.
    mode = (phase_mode or "direct").lower().strip()
    if mode.startswith("reg"):
        phase_list = ["p", "P", "Pg", "Pn", "s", "S", "Sg", "Sn"]
        p_names = {"P", "p", "Pg", "Pn"}
        s_names = {"S", "s", "Sg", "Sn"}
    else:
        phase_list = ["p", "P", "s", "S"]
        p_names = {"P", "p"}
        s_names = {"S", "s"}

    tts = mdl.get_travel_times(
        source_depth_in_km=float(event.depth_km),
        distance_in_degree=dist_deg,
        phase_list=phase_list,
    )

    def first(names: set[str]) -> tuple[float | None, str | None]:
        hits = [(float(tt.time), str(tt.name)) for tt in tts if str(tt.name) in names]
        if not hits:
            return (None, None)
        hits.sort(key=lambda x: x[0])
        return hits[0]

    p_tt, p_phase = first(p_names)
    s_tt, s_phase = first(s_names)

    p_time = event.origin_time_utc + float(p_tt) if p_tt is not None else None
    s_time = event.origin_time_utc + float(s_tt) if s_tt is not None else None
    return PredictedArrivals(
        p_time_utc=p_time,
        s_time_utc=s_time,
        distance_deg=dist_deg,
        p_phase=p_phase,
        s_phase=s_phase,
    )
