from __future__ import annotations

import uuid
from obspy import UTCDateTime
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from focmech_gui.domain.event import Event


_EVENT_ID_NAMESPACE = uuid.UUID("5ad0b5b8-1c7e-4b5a-a0a3-4c9c9f9d2c0f")


@dataclass(frozen=True)
class EventImportResult:
    events: list[Event]
    normalized_df: pd.DataFrame


def _uuid5_from_public_id(public_id: str) -> str:
    return str(uuid.uuid5(_EVENT_ID_NAMESPACE, public_id))


def import_events_csv(path: str | Path) -> EventImportResult:
    path = Path(path)
    df = pd.read_csv(path, skipinitialspace=True)

    required = {
        "date-time",
        "latitude",
        "longitude",
        "depth",
        "errH",
        "errZ",
        "publicId",
    }
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    # Normalize.
    norm = pd.DataFrame()
    norm["publicId"] = df["publicId"].astype(str)
    norm["event_id"] = norm["publicId"].map(_uuid5_from_public_id)
    norm["origin_time"] = pd.to_datetime(df["date-time"], utc=True)
    norm["latitude"] = df["latitude"].astype(float)
    norm["longitude"] = df["longitude"].astype(float)
    norm["depth_km"] = df["depth"].astype(float)
    norm["horz_uncert_km"] = df["errH"].astype(float)
    norm["vert_uncert_km"] = df["errZ"].astype(float)

    # Stable ordering.
    norm = norm.sort_values(by=["origin_time", "event_id"]).reset_index(drop=True)

    events: list[Event] = []
    for _, row in norm.iterrows():
        events.append(
            Event(
                event_id=str(row["event_id"]),
                public_id=str(row["publicId"]),
                origin_time_utc=UTCDateTime(row["origin_time"]),
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                depth_km=float(row["depth_km"]),
                horz_uncert_km=float(row["horz_uncert_km"])
                if pd.notna(row["horz_uncert_km"])
                else None,
                vert_uncert_km=float(row["vert_uncert_km"])
                if pd.notna(row["vert_uncert_km"])
                else None,
            )
        )

    return EventImportResult(events=events, normalized_df=norm)


def write_events_norm_csv(df: pd.DataFrame, out_dir: str | Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "events_norm.csv"
    df.to_csv(out_path, index=False)
    return out_path
