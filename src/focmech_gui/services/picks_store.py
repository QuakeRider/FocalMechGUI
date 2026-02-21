from __future__ import annotations

from pathlib import Path

import pandas as pd

from focmech_gui.domain.pick import PolarityPick


_COLS = [
    "phase",
    "event_id",
    "publicId",
    "network",
    "station",
    "channel",
    "tP_utc",
    "polarity",
    "polarity_weight",
    "confidence",
    "pick_comp",
    "signal_amp",
    "noise_amp",
    "amp_method",
    "amp_target",
    "s_component",
    "amp_band_fmin_hz",
    "amp_band_fmax_hz",
    "signal_win_start_s",
    "signal_win_end_s",
    "noise_win_start_s",
    "noise_win_end_s",
    "amplitude",
    "amplitude_unit",
    "amplitude_t_utc",
]


def load_picks_df(project_dir: str | Path) -> pd.DataFrame:
    """Load picks.csv if present, else an empty DataFrame.

    This function is tolerant of older picks.csv versions that don't contain
    the newer optional columns.
    """
    project_dir = Path(project_dir)
    picks_path = project_dir / "picks.csv"
    if not picks_path.exists():
        return pd.DataFrame(columns=_COLS)

    df = pd.read_csv(picks_path, skipinitialspace=True)

    string_cols = {
        "phase",
        "event_id",
        "publicId",
        "network",
        "station",
        "channel",
        "tP_utc",
        "polarity",
        "confidence",
        "pick_comp",
        "amp_method",
        "amp_target",
        "s_component",
        "amplitude_unit",
        "amplitude_t_utc",
    }
    for c in _COLS:
        if c in df.columns:
            continue
        if c == "phase":
            df[c] = "P"
        else:
            df[c] = "" if c in string_cols else None

    # Normalize phase values.
    df["phase"] = df["phase"].astype(str).str.upper().replace({"": "P"})

    return df[_COLS].copy()


def upsert_polarity_pick(project_dir: str | Path, pick: PolarityPick) -> Path:
    """Upsert a polarity pick into project picks.csv."""
    project_dir = Path(project_dir)
    out_path = project_dir / "picks.csv"

    row = {
        "phase": (pick.phase or "P").upper(),
        "event_id": pick.event_id,
        "publicId": pick.public_id,
        "network": pick.network,
        "station": pick.station,
        "channel": pick.channel,
        "tP_utc": pick.tP_utc.isoformat(),
        "polarity": pick.polarity,
        "polarity_weight": float(pick.polarity_weight),
        "confidence": pick.confidence or "",
        "pick_comp": pick.pick_comp or "",
        "signal_amp": float(pick.signal_amp) if pick.signal_amp is not None else "",
        "noise_amp": float(pick.noise_amp) if pick.noise_amp is not None else "",
        "amp_method": pick.amp_method or "",
        "amp_target": pick.amp_target or "",
        "s_component": pick.s_component or "",
        "amp_band_fmin_hz": float(pick.amp_band_fmin_hz)
        if pick.amp_band_fmin_hz is not None
        else "",
        "amp_band_fmax_hz": float(pick.amp_band_fmax_hz)
        if pick.amp_band_fmax_hz is not None
        else "",
        "signal_win_start_s": float(pick.signal_win_start_s)
        if pick.signal_win_start_s is not None
        else "",
        "signal_win_end_s": float(pick.signal_win_end_s)
        if pick.signal_win_end_s is not None
        else "",
        "noise_win_start_s": float(pick.noise_win_start_s)
        if pick.noise_win_start_s is not None
        else "",
        "noise_win_end_s": float(pick.noise_win_end_s)
        if pick.noise_win_end_s is not None
        else "",
        # Deprecated legacy fields.
        "amplitude": float(pick.amplitude) if pick.amplitude is not None else "",
        "amplitude_unit": pick.amplitude_unit or "",
        "amplitude_t_utc": pick.amplitude_t_utc.isoformat()
        if pick.amplitude_t_utc is not None
        else "",
    }

    df = load_picks_df(project_dir)

    # Upsert on (event_id, phase, network, station).
    # We keep exactly one pick per station per phase per event in picks.csv.
    if not df.empty:
        mask = (
            (df["phase"].astype(str).str.upper() == (pick.phase or "P").upper())
            & (df["event_id"].astype(str) == pick.event_id)
            & (df["network"].astype(str) == pick.network)
            & (df["station"].astype(str) == pick.station)
        )
        df = df.loc[~mask].copy()

    if df.empty:
        df = pd.DataFrame([row], columns=_COLS)
    else:
        df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    df = df[_COLS]
    df.to_csv(out_path, index=False)
    return out_path
