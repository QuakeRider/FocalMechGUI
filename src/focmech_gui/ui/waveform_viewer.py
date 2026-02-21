from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import cast

import numpy as np
import pyqtgraph as pg
from obspy import read
from obspy.core.stream import Stream
from obspy.core.utcdatetime import UTCDateTime
from obspy.geodetics.base import gps2dist_azimuth

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


@dataclass
class FilterBand:
    fmin: float = 0.5
    fmax: float = 8.0


class WaveformViewer(QWidget):
    """Minimal 3-component waveform viewer.

    Notes:
    - P arrival picking is enforced on Z only.
    - Horizontal display can optionally be rotated (NE->RT) for easier S picking.
    - Amplitudes are not clicked; they are computed from time windows using the
      currently displayed (bandpassed) data.
    """

    arrival_picked = Signal(str, object)  # phase, datetime

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._stream: Stream | None = None
        self._current_net: str | None = None
        self._current_sta: str | None = None

        self._band = FilterBand()

        # If set, x-axis is seconds relative to this reference time (usually event origin).
        self._ref_time: UTCDateTime | None = None

        # Manual picks stored as absolute UTC times.
        self._manual_arrival_time: dict[str, UTCDateTime | None] = {
            "P": None,
            "S": None,
        }

        # Track which plot slot (Z/N/E) was used for the last pick per phase.
        self._last_pick_slot_for_phase: dict[str, str] = {"P": "Z", "S": "Z"}

        # Horizontal display mode: show N/E or rotate and show R/T.
        self._horiz_mode: str = "NE"  # NE | RT
        self._back_azimuth_deg: float | None = None

        self._active_phase: str = "P"  # P or S

        # Plot slots are always Z, N, E.
        self._trace_start: dict[str, UTCDateTime | None] = {
            "Z": None,
            "N": None,
            "E": None,
        }
        self._selected_channel: dict[str, str | None] = {
            "Z": None,
            "N": None,
            "E": None,
        }
        self._display: dict[str, dict[str, object] | None] = {
            "Z": None,
            "N": None,
            "E": None,
        }
        self._display_h: dict[str, object] | None = None
        self._display_t: dict[str, object] | None = (
            None  # Transverse (T) component for SH amplitude
        )

        # Track traces that failed response removal (excluded from amplitude calculations)
        self._mseed_path: Path | None = None
        self._failed_response_traces: set[tuple[str, str, str, str]] = set()
        self._response_status_available = False

        pg.setConfigOptions(antialias=True)

        layout = QVBoxLayout(self)

        controls = QWidget()
        c_layout = QHBoxLayout(controls)
        c_layout.setContentsMargins(0, 0, 0, 0)

        c_layout.addWidget(QLabel("Bandpass:"))
        self._fmin = QDoubleSpinBox()
        self._fmin.setRange(0.01, 50.0)
        self._fmin.setDecimals(2)
        self._fmin.setValue(self._band.fmin)
        c_layout.addWidget(self._fmin)
        c_layout.addWidget(QLabel("-"))
        self._fmax = QDoubleSpinBox()
        self._fmax.setRange(0.01, 50.0)
        self._fmax.setDecimals(2)
        self._fmax.setValue(self._band.fmax)
        c_layout.addWidget(self._fmax)
        c_layout.addWidget(QLabel("Hz"))

        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._on_apply_filter)
        c_layout.addWidget(apply_btn)
        c_layout.addStretch(1)

        layout.addWidget(controls)

        self._plots: dict[str, pg.PlotWidget] = {}
        for slot in ["Z", "N", "E"]:
            pw = pg.PlotWidget()
            pw.showGrid(x=True, y=True, alpha=0.2)
            pw.setLabel("left", slot)
            pw.setLabel("bottom", "t", units="s")
            pw.getPlotItem().getAxis("bottom").setStyle(showValues=True)
            pw.setMouseEnabled(x=True, y=False)
            layout.addWidget(pw)
            self._plots[slot] = pw

        # Picking: click on plot to set arrival time.
        for slot in ["Z", "N", "E"]:
            self._plots[slot].scene().sigMouseClicked.connect(
                partial(self._on_mouse_clicked, slot=slot)
            )

    # ------------------------- public API -------------------------

    def set_active_phase(self, phase: str) -> None:
        p = (phase or "P").upper().strip()
        self._active_phase = "S" if p == "S" else "P"

    def set_horizontal_mode(self, mode: str) -> None:
        m = (mode or "NE").upper().strip()
        self._horiz_mode = "RT" if m.startswith("R") else "NE"
        self._replot()

    def horizontal_mode(self) -> str:
        return self._horiz_mode

    def set_back_azimuth_deg(self, baz_deg: float | None) -> None:
        try:
            self._back_azimuth_deg = float(baz_deg) if baz_deg is not None else None
        except Exception:
            self._back_azimuth_deg = None
        if self._horiz_mode == "RT":
            self._replot()

    def set_back_azimuth_from_latlon(
        self,
        event_lat: float,
        event_lon: float,
        station_lat: float,
        station_lon: float,
    ) -> None:
        """Compute and set station back-azimuth (degrees).

        We use the azimuth from station->event, which is the back-azimuth at the station.
        """
        try:
            _, az, _ = gps2dist_azimuth(station_lat, station_lon, event_lat, event_lon)
            self.set_back_azimuth_deg(float(az))
        except Exception:
            self.set_back_azimuth_deg(None)

    def set_manual_arrivals(
        self, p_time_utc: object | None, s_time_utc: object | None
    ) -> None:
        """Set the currently displayed manual arrivals (station-specific)."""
        self._manual_arrival_time["P"] = UTCDateTime(p_time_utc) if p_time_utc else None
        self._manual_arrival_time["S"] = UTCDateTime(s_time_utc) if s_time_utc else None
        self._replot()

    def set_reference_time(self, t_utc: object | None) -> None:
        """Set reference time for x-axis and pick conversion.

        If set, x is plotted as seconds relative to this time.
        """
        self._ref_time = UTCDateTime(t_utc) if t_utc else None
        self._replot()

    def list_stations(self) -> list[tuple[str, str]]:
        """Return unique (network, station) pairs in the loaded stream."""
        if not self._stream:
            return []
        pairs: set[tuple[str, str]] = set()
        for tr in self._stream:
            net = str(getattr(tr.stats, "network", "") or "")
            sta = str(getattr(tr.stats, "station", "") or "")
            if net and sta:
                pairs.add((net, sta))
        return sorted(pairs)

    def list_channels(self, network: str, station: str) -> list[str]:
        """Return unique channel codes for a given station."""
        if not self._stream:
            return []
        st = self._stream.select(network=network, station=station)
        chans = {str(tr.stats.channel or "") for tr in st}
        return sorted([c for c in chans if c])

    def _load_response_status(self, mseed_path: Path) -> None:
        """Load response removal status file to exclude failed traces from amplitude calculations."""
        self._failed_response_traces.clear()
        self._response_status_available = False
        status_path = mseed_path.with_suffix(".response_status.json")
        if not status_path.exists():
            return
        try:
            import json

            status = json.loads(status_path.read_text())
            for trace_info in status.get("failed_traces", []):
                key = (
                    str(trace_info.get("network", "")),
                    str(trace_info.get("station", "")),
                    str(trace_info.get("channel", "")),
                    str(trace_info.get("location", "")),
                )
                self._failed_response_traces.add(key)
            self._response_status_available = True
        except Exception:
            # Fail closed: if status parsing fails, do not allow amplitude extraction.
            self._failed_response_traces.clear()
            self._response_status_available = False

    def load_mseed(self, path: str | Path) -> None:
        path = Path(path)
        self._mseed_path = path
        self._stream = read(str(path))
        self._current_net = None
        self._current_sta = None
        self._clear_plots()
        self._load_response_status(path)

    def clear(self) -> None:
        self._stream = None
        self._current_net = None
        self._current_sta = None
        self._mseed_path = None
        self._failed_response_traces.clear()
        self._response_status_available = False
        self._clear_plots()

    def set_station(self, network: str, station: str) -> None:
        self._current_net = network
        self._current_sta = station
        self._replot()

    def selected_channel(self, slot: str) -> str | None:
        """Best-effort: channel code currently associated with plot slot."""
        s = (slot or "").upper().strip()
        return cast(str | None, self._selected_channel.get(s))

    def pick_slot_for_phase(self, phase: str) -> str:
        p = (phase or "P").upper().strip()
        ph = "S" if p == "S" else "P"
        return self._last_pick_slot_for_phase.get(ph, "Z")

    def pick_channel_for_phase(self, phase: str) -> str | None:
        slot = self.pick_slot_for_phase(phase)
        return self.selected_channel(slot)

    def slot_label(self, slot: str) -> str:
        s = (slot or "").upper().strip()
        if s == "N" and self._horiz_mode == "RT":
            return "R"
        if s == "E" and self._horiz_mode == "RT":
            return "T"
        return s if s in {"Z", "N", "E"} else "Z"

    def current_bandpass_hz(self) -> tuple[float, float]:
        return (float(self._band.fmin), float(self._band.fmax))

    def compute_window_metrics(
        self,
        phase: str,
        pick_time_utc: object,
        noise_win_s: tuple[float, float],
        signal_win_s: tuple[float, float],
        method: str = "max_abs",
        s_component: str = "auto",
    ) -> dict[str, object]:
        """Compute windowed signal/noise amplitudes from displayed data.

        - P uses Z.
        - S uses SH (transverse) when available and requested, else horizontal magnitude.

        Args:
            phase: "P" or "S"
            pick_time_utc: Pick time as UTCDateTime or string
            noise_win_s: (start, end) of noise window in seconds relative to pick
            signal_win_s: (start, end) of signal window in seconds relative to pick
            method: "max_abs" for peak amplitude or "rms" for root-mean-square amplitude
            s_component: "auto", "sh", or "h" for S-wave component selection
                "auto" = use SH when available (RT mode with back-azimuth), else H
                "sh" = use transverse (T) component only
                "h" = use horizontal magnitude sqrt(N^2+E^2)

        Returns keys: ok(bool), signal_amp, noise_amp, method, band_fmin_hz, band_fmax_hz, target, s_component_used.
        """
        ph = (phase or "P").upper().strip()
        ph = "S" if ph == "S" else "P"
        method = (method or "max_abs").lower().strip()
        s_component = (s_component or "auto").lower().strip()
        try:
            t_pick = UTCDateTime(pick_time_utc)
        except Exception:
            t_pick = None
        fmin, fmax = self.current_bandpass_hz()

        def extract_window(
            disp: dict[str, object], w0: float, w1: float
        ) -> np.ndarray | None:
            """Extract data segment for the specified window."""
            if t_pick is None:
                return None
            sr_raw = disp.get("sr")
            sr = 0.0
            if isinstance(sr_raw, str):
                try:
                    sr = float(sr_raw.strip()) if sr_raw.strip() else 0.0
                except Exception:
                    sr = 0.0
            elif sr_raw is not None:
                try:
                    sr = float(str(sr_raw))
                except Exception:
                    sr = 0.0
            y = cast(np.ndarray, disp.get("y"))
            start = cast(UTCDateTime, disp.get("start"))
            if sr <= 0 or y is None or start is None or len(y) == 0:
                return None
            t0 = t_pick + float(w0)
            t1 = t_pick + float(w1)
            if t1 <= t0:
                return None
            i0 = int(round(float(t0 - start) * sr))
            i1 = int(round(float(t1 - start) * sr))
            i0 = max(0, min(i0, len(y)))
            i1 = max(0, min(i1, len(y)))
            if i1 <= i0:
                return None
            seg = y[i0:i1]
            if seg.size == 0:
                return None
            return seg

        def max_abs_window(
            disp: dict[str, object], w0: float, w1: float
        ) -> float | None:
            """Compute peak absolute amplitude in window."""
            seg = extract_window(disp, w0, w1)
            if seg is None:
                return None
            return float(np.max(np.abs(seg)))

        def rms_window(disp: dict[str, object], w0: float, w1: float) -> float | None:
            """Compute RMS (root-mean-square) amplitude in window.

            RMS is more robust than peak amplitude for S/P ratio measurements
            as it represents average signal energy and is less sensitive to
            single-sample outliers (Hardebeck & Shearer, 2003).
            """
            seg = extract_window(disp, w0, w1)
            if seg is None:
                return None
            return float(np.sqrt(np.mean(seg**2)))

        def is_response_failed(disp: dict[str, object] | None) -> bool:
            """Check if this trace failed instrument response removal."""
            if not disp or not self._current_net or not self._current_sta:
                return False
            channel = str(disp.get("channel", ""))
            location = str(disp.get("location", "") or "")
            key = (self._current_net, self._current_sta, channel, location)
            if key in self._failed_response_traces:
                return True
            if (
                location
                and (
                    self._current_net,
                    self._current_sta,
                    channel,
                    "",
                )
                in self._failed_response_traces
            ):
                return True
            if not location:
                return any(
                    net == self._current_net
                    and sta == self._current_sta
                    and cha == channel
                    for net, sta, cha, _ in self._failed_response_traces
                )
            return False

        # Select amplitude computation function based on method
        amp_func = rms_window if method == "rms" else max_abs_window

        if not self._response_status_available:
            return {
                "ok": False,
                "signal_amp": None,
                "noise_amp": None,
                "method": method,
                "band_fmin_hz": fmin,
                "band_fmax_hz": fmax,
                "target": "Z" if ph == "P" else "H",
                "error": "Response status unavailable; run preprocessing before amplitude extraction",
            }

        if ph == "P":
            disp = self._display.get("Z") or None
            if not disp:
                return {
                    "ok": False,
                    "signal_amp": None,
                    "noise_amp": None,
                    "method": method,
                    "band_fmin_hz": fmin,
                    "band_fmax_hz": fmax,
                    "target": "Z",
                }
            # Exclude traces that failed response removal
            if is_response_failed(disp):
                return {
                    "ok": False,
                    "signal_amp": None,
                    "noise_amp": None,
                    "method": method,
                    "band_fmin_hz": fmin,
                    "band_fmax_hz": fmax,
                    "target": "Z",
                    "error": "Instrument response removal failed",
                }
            noise = amp_func(disp, float(noise_win_s[0]), float(noise_win_s[1]))
            sig = amp_func(disp, float(signal_win_s[0]), float(signal_win_s[1]))
            return {
                "ok": bool(
                    noise is not None and sig is not None and noise > 0 and sig > 0
                ),
                "signal_amp": sig,
                "noise_amp": noise,
                "method": method,
                "band_fmin_hz": fmin,
                "band_fmax_hz": fmax,
                "target": "Z",
            }

        # S-wave amplitude measurement
        # Determine which component to use based on s_component parameter
        use_sh = False
        if s_component == "sh":
            use_sh = True
        elif s_component == "auto":
            # Use SH when available (RT mode with back-azimuth)
            use_sh = (
                self._horiz_mode == "RT"
                and self._back_azimuth_deg is not None
                and self._display_t is not None
            )

        if use_sh and self._display_t is not None:
            # Use SH (transverse) component - preferred for focal mechanisms
            disp_s = self._display_t
            target = "T"  # Transverse/SH
            s_comp_used = "SH"
            # Check response status for T component (derived from N/E)
            disp_n = self._display.get("N")
            disp_e = self._display.get("E")
            if is_response_failed(disp_n) or is_response_failed(disp_e):
                return {
                    "ok": False,
                    "signal_amp": None,
                    "noise_amp": None,
                    "method": method,
                    "band_fmin_hz": fmin,
                    "band_fmax_hz": fmax,
                    "target": "T",
                    "s_component": "SH",
                    "error": "Instrument response removal failed for horizontal component(s)",
                }
        else:
            # Use horizontal magnitude
            disp_s = self._display_h
            if not disp_s:
                return {
                    "ok": False,
                    "signal_amp": None,
                    "noise_amp": None,
                    "method": method,
                    "band_fmin_hz": fmin,
                    "band_fmax_hz": fmax,
                    "target": "H",
                    "s_component": "H",
                }
            target = "H"
            s_comp_used = "H"
            # Check response status for horizontal components
            disp_n = self._display.get("N")
            disp_e = self._display.get("E")
            if is_response_failed(disp_n) or is_response_failed(disp_e):
                return {
                    "ok": False,
                    "signal_amp": None,
                    "noise_amp": None,
                    "method": method,
                    "band_fmin_hz": fmin,
                    "band_fmax_hz": fmax,
                    "target": "H",
                    "s_component": "H",
                    "error": "Instrument response removal failed for horizontal component(s)",
                }

        noise = amp_func(disp_s, float(noise_win_s[0]), float(noise_win_s[1]))
        sig = amp_func(disp_s, float(signal_win_s[0]), float(signal_win_s[1]))
        return {
            "ok": bool(noise is not None and sig is not None and noise > 0 and sig > 0),
            "signal_amp": sig,
            "noise_amp": noise,
            "method": method,
            "band_fmin_hz": fmin,
            "band_fmax_hz": fmax,
            "target": target,
            "s_component": s_comp_used,
        }

    # ------------------------- plotting -------------------------

    def _on_apply_filter(self) -> None:
        fmin = float(self._fmin.value())
        fmax = float(self._fmax.value())
        if fmin >= fmax:
            return
        self._band = FilterBand(fmin=fmin, fmax=fmax)
        self._replot()

    def _clear_plots(self) -> None:
        for pw in self._plots.values():
            pw.clear()
        self._trace_start = {"Z": None, "N": None, "E": None}
        self._selected_channel = {"Z": None, "N": None, "E": None}
        self._display = {"Z": None, "N": None, "E": None}
        self._display_h = None
        self._display_t = None

        # Default plot labels (rotation may override in _replot).
        self._plots["Z"].setLabel("left", "Z")
        self._plots["N"].setLabel("left", "N")
        self._plots["E"].setLabel("left", "E")

    def _replot(self) -> None:
        self._clear_plots()
        if not self._stream or not self._current_net or not self._current_sta:
            return

        st = self._stream.select(network=self._current_net, station=self._current_sta)
        if not st:
            return

        # Best-effort component selection: look for channels ending with Z/N/E.
        by_comp: dict[str, list] = {"Z": [], "N": [], "E": []}
        for tr in st:
            chan = tr.stats.channel or ""
            last = chan[-1:].upper()
            if last in {"Z", "3"}:
                comp = "Z"
            elif last in {"N", "1"}:
                comp = "N"
            elif last in {"E", "2"}:
                comp = "E"
            else:
                comp = ""
            if comp in by_comp:
                by_comp[comp].append(tr)

        def filter_trace(tr) -> dict[str, object]:
            trc = tr.copy()
            trc.detrend("demean")
            trc.taper(0.01)
            trc.filter(
                "bandpass",
                freqmin=self._band.fmin,
                freqmax=self._band.fmax,
                corners=4,
                zerophase=True,
            )
            return {
                "sr": float(trc.stats.sampling_rate),
                "y": trc.data.astype(np.float64),
                "start": trc.stats.starttime,
                "channel": str(trc.stats.channel or ""),
                "location": str(trc.stats.location or ""),
            }

        filtered: dict[str, dict[str, object]] = {}
        for comp in ["Z", "N", "E"]:
            traces = by_comp[comp]
            if not traces:
                continue
            tr = sorted(
                traces, key=lambda t: float(t.stats.sampling_rate), reverse=True
            )[0]
            self._selected_channel[comp] = str(tr.stats.channel or "")
            filtered[comp] = filter_trace(tr)

        def align_two(
            a: dict[str, object], b: dict[str, object]
        ) -> tuple[UTCDateTime, float, np.ndarray, np.ndarray] | None:
            sr_a = float(cast(float, a.get("sr") or 0.0))
            sr_b = float(cast(float, b.get("sr") or 0.0))
            ya = cast(np.ndarray, a.get("y"))
            yb = cast(np.ndarray, b.get("y"))
            sa = cast(UTCDateTime, a.get("start"))
            sb = cast(UTCDateTime, b.get("start"))
            if (
                sr_a <= 0
                or sr_b <= 0
                or ya is None
                or yb is None
                or sa is None
                or sb is None
            ):
                return None
            ea = sa + (len(ya) - 1) / sr_a
            eb = sb + (len(yb) - 1) / sr_b
            s0 = max(sa, sb)
            e0 = min(ea, eb)
            if e0 <= s0:
                return None
            sr = max(sr_a, sr_b)
            n = int(np.floor(float(e0 - s0) * sr)) + 1
            if n < 2:
                return None
            t = np.arange(n, dtype=np.float64) / sr
            ta = (np.arange(len(ya), dtype=np.float64) / sr_a) + float(sa - s0)
            tb = (np.arange(len(yb), dtype=np.float64) / sr_b) + float(sb - s0)
            ya_i = np.interp(t, ta, ya)
            yb_i = np.interp(t, tb, yb)
            return (s0, sr, ya_i.astype(np.float64), yb_i.astype(np.float64))

        def plot_slot(
            slot: str, y: np.ndarray, sr: float, start: UTCDateTime, channel: str
        ) -> None:
            x0 = float(start - self._ref_time) if self._ref_time else 0.0
            x = x0 + (np.arange(len(y), dtype=np.float64) / float(sr))
            pw = self._plots[slot]
            pw.plot(x, y, pen=pg.mkPen(color=(0, 150, 220), width=1))
            self._trace_start[slot] = start
            self._display[slot] = {
                "sr": float(sr),
                "y": y,
                "start": start,
                "x0": x0,
                "channel": channel,
            }
            self._add_overlays(slot, pw)

        # Plot Z (if present)
        if "Z" in filtered:
            z = filtered["Z"]
            plot_slot(
                "Z",
                cast(np.ndarray, z["y"]),
                float(cast(float, z["sr"])),
                cast(UTCDateTime, z["start"]),
                str(z.get("channel") or ""),
            )

        # Plot horizontals.
        if "N" in filtered and "E" in filtered:
            aligned = align_two(filtered["N"], filtered["E"])
            if aligned is not None:
                start_h, sr_h, y_n, y_e = aligned
                # Horizontal magnitude for S amplitude windows.
                self._display_h = {
                    "sr": float(sr_h),
                    "y": np.sqrt((y_n**2) + (y_e**2)),
                    "start": start_h,
                }

                # Optional NE->RT rotation for display.
                y1 = y_n
                y2 = y_e
                if self._horiz_mode == "RT" and self._back_azimuth_deg is not None:
                    baz = np.deg2rad(float(self._back_azimuth_deg))
                    y1 = (y_n * np.cos(baz)) + (y_e * np.sin(baz))  # Radial (R)
                    y2 = (-y_n * np.sin(baz)) + (y_e * np.cos(baz))  # Transverse (T/SH)
                    # Store T component for SH amplitude measurement
                    self._display_t = {
                        "sr": float(sr_h),
                        "y": y2,  # Transverse component (SH)
                        "start": start_h,
                    }
                    self._plots["N"].setLabel("left", "R")
                    self._plots["E"].setLabel("left", "T")
                else:
                    self._display_t = None
                    self._plots["N"].setLabel("left", "N")
                    self._plots["E"].setLabel("left", "E")

                plot_slot(
                    "N",
                    y1,
                    float(cast(float, sr_h)),
                    start_h,
                    str(filtered["N"].get("channel") or ""),
                )
                plot_slot(
                    "E",
                    y2,
                    float(cast(float, sr_h)),
                    start_h,
                    str(filtered["E"].get("channel") or ""),
                )
                return

        # Fallback if only one horizontal exists (no horizontal magnitude).
        for slot in ["N", "E"]:
            if slot not in filtered:
                continue
            d = filtered[slot]
            self._plots[slot].setLabel("left", slot)
            plot_slot(
                slot,
                cast(np.ndarray, d["y"]),
                float(cast(float, d["sr"])),
                cast(UTCDateTime, d["start"]),
                str(d.get("channel") or ""),
            )

    def _add_overlays(self, slot: str, pw: pg.PlotWidget) -> None:
        start = self._trace_start.get(slot)
        if start is None:
            return

        # Event origin reference (x=0) when using reference time.
        if self._ref_time is not None:
            pw.addItem(
                pg.InfiniteLine(
                    pos=0.0,
                    angle=90,
                    movable=False,
                    pen=pg.mkPen((160, 160, 160), width=1, style=Qt.DotLine),
                )
            )

        def add_line(t: UTCDateTime, color, dashed: bool) -> None:
            x = float(t - self._ref_time) if self._ref_time else float(t - start)
            pen = pg.mkPen(
                color, width=2, style=Qt.DashLine if dashed else Qt.SolidLine
            )
            pw.addItem(pg.InfiniteLine(pos=x, angle=90, movable=False, pen=pen))

        # Manual arrival picks (solid).
        if self._manual_arrival_time.get("P") is not None:
            add_line(
                cast(UTCDateTime, self._manual_arrival_time["P"]),
                (220, 50, 50),
                dashed=False,
            )
        if self._manual_arrival_time.get("S") is not None:
            add_line(
                cast(UTCDateTime, self._manual_arrival_time["S"]),
                (50, 50, 220),
                dashed=False,
            )

    def _on_mouse_clicked(self, evt, slot: str = "Z") -> None:
        if evt.button() != Qt.LeftButton:
            return

        slot = (slot or "Z").upper().strip()
        if slot not in {"Z", "N", "E"}:
            slot = "Z"

        phase = self._active_phase
        if phase == "P" and slot != "Z":
            return

        start = self._trace_start.get(slot)
        if start is None:
            return

        vb = self._plots[slot].getViewBox()
        mp = vb.mapSceneToView(evt.scenePos())
        x = float(mp.x())
        if x < 0:
            return

        if self._ref_time:
            t_pick = self._ref_time + x
        else:
            t_pick = start + x

        self._manual_arrival_time[phase] = t_pick
        self._last_pick_slot_for_phase[phase] = slot
        self._replot()
        self.arrival_picked.emit(phase, t_pick.datetime)
