from __future__ import annotations

from dataclasses import dataclass

from obspy import UTCDateTime


@dataclass(frozen=True)
class PolarityPick:
    event_id: str
    public_id: str
    network: str
    station: str
    channel: str
    tP_utc: UTCDateTime
    polarity: str  # U/D/?
    polarity_weight: float
    phase: str = "P"  # P or S
    # Optional extra metadata used by the GUI (not required by SKHASH).
    confidence: str | None = None  # good/fair/poor

    # Which displayed component was used for arrival picking (Z/N/E/R/T).
    pick_comp: str | None = None

    # Window-based amplitude metrics (computed from currently displayed traces).
    signal_amp: float | None = None
    noise_amp: float | None = None
    amp_method: str | None = None  # e.g., max_abs, rms
    amp_target: str | None = None  # Z for P, H for S, T for SH
    amp_band_fmin_hz: float | None = None
    amp_band_fmax_hz: float | None = None
    signal_win_start_s: float | None = None
    signal_win_end_s: float | None = None
    noise_win_start_s: float | None = None
    noise_win_end_s: float | None = None

    # S-wave component used for amplitude measurement (for focal mechanism S/P ratios).
    # "SH" = transverse component (preferred)
    # "H" = horizontal magnitude sqrt(N^2+E^2)
    s_component: str | None = None

    # Deprecated: legacy click-based amplitude fields.
    amplitude: float | None = None
    amplitude_unit: str | None = None
    amplitude_t_utc: UTCDateTime | None = None
