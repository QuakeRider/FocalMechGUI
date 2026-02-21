from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd


_COLS = [
    "event_id",
    "network",
    "station",
    "is_skipped",
    "note",
    "updated_utc",
]


def load_station_status_df(project_dir: str | Path) -> pd.DataFrame:
    """Load station_status.csv if present, else an empty DataFrame.

    This stores per-(event, station) workflow flags like "skipped".
    """
    project_dir = Path(project_dir)
    path = project_dir / "station_status.csv"
    if not path.exists():
        return pd.DataFrame(columns=_COLS)

    df = pd.read_csv(path, skipinitialspace=True)
    for c in _COLS:
        if c in df.columns:
            continue
        if c in {"event_id", "network", "station", "note", "updated_utc"}:
            df[c] = ""
        else:
            df[c] = False

    # Normalize types.
    df["event_id"] = df["event_id"].astype(str)
    df["network"] = df["network"].astype(str)
    df["station"] = df["station"].astype(str)

    def to_bool(x: object) -> bool:
        s = str(x or "").strip().lower()
        if s in {"1", "true", "t", "yes", "y"}:
            return True
        if s in {"0", "false", "f", "no", "n", ""}:
            return False
        try:
            return bool(int(s))
        except Exception:
            return False

    df["is_skipped"] = df["is_skipped"].apply(to_bool)
    return df[_COLS].copy()


def upsert_station_skipped(
    project_dir: str | Path,
    event_id: str,
    network: str,
    station: str,
    is_skipped: bool,
    note: str = "",
) -> Path:
    """Upsert a station skip flag into station_status.csv."""
    project_dir = Path(project_dir)
    out_path = project_dir / "station_status.csv"

    row = {
        "event_id": str(event_id),
        "network": str(network),
        "station": str(station),
        "is_skipped": bool(is_skipped),
        "note": str(note or ""),
        "updated_utc": datetime.utcnow().isoformat(),
    }

    df = load_station_status_df(project_dir)
    if not df.empty:
        mask = (
            (df["event_id"].astype(str) == str(event_id))
            & (df["network"].astype(str) == str(network))
            & (df["station"].astype(str) == str(station))
        )
        df = df.loc[~mask].copy()

    if df.empty:
        df = pd.DataFrame([row], columns=_COLS)
    else:
        df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    df = df[_COLS]
    df.to_csv(out_path, index=False)
    return out_path
