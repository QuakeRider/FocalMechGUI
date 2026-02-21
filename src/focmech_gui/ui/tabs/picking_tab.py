from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import cast

from obspy import UTCDateTime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.domain.pick import PolarityPick
from focmech_gui.infra.task_runner import TaskRunner
from focmech_gui.services.picks_store import load_picks_df, upsert_polarity_pick
from focmech_gui.services.station_status_store import (
    load_station_status_df,
    upsert_station_skipped,
)
from focmech_gui.ui.waveform_viewer import WaveformViewer


@dataclass
class PickingContext:
    project_dir: Path | None = None
    events: list[Event] | None = None
    event: Event | None = None
    raw_mseed: Path | None = None
    base_mseed: Path | None = None
    stationxml: Path | None = None
    stations: list[StationChannel] | None = None


class PickingTab(QWidget):
    """Picking tab: event/station selection + waveform viewer + pick storage."""

    event_requested = Signal(str)  # event_id
    picks_updated = Signal()

    def __init__(self, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._ctx = PickingContext()
        self._current_station: tuple[str, str] | None = None  # net, sta
        self._arrival_by_phase: dict[str, UTCDateTime | None] = {"P": None, "S": None}
        self._amp_metrics_by_phase: dict[str, dict[str, object] | None] = {
            "P": None,
            "S": None,
        }
        self._suppress_event_request = False
        self._suppress_station_item_changed = False
        self._inv_cache_path: Path | None = None
        self._inv_cache = None

        layout = QVBoxLayout(self)

        header = QWidget()
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("Picking"))

        self._refresh_btn = QPushButton("Refresh Status")
        self._refresh_btn.clicked.connect(self._refresh_tables)
        h.addWidget(self._refresh_btn)

        self._skip_btn = QPushButton("Skip Station")
        self._skip_btn.setToolTip(
            "Mark the currently selected station as skipped for this event and jump to the next unpicked station."
        )
        self._skip_btn.clicked.connect(self._on_skip_station)
        h.addWidget(self._skip_btn)

        h.addStretch(1)
        layout.addWidget(header)

        main_split = QSplitter(Qt.Horizontal)
        main_split.setChildrenCollapsible(False)
        main_split.setHandleWidth(10)
        main_split.setOpaqueResize(True)
        layout.addWidget(main_split, 1)

        # Left: event + station tables (resizable)
        left_split = QSplitter(Qt.Vertical)
        left_split.setChildrenCollapsible(False)
        left_split.setHandleWidth(8)
        left_split.setOpaqueResize(True)

        events_panel = QWidget()
        ev_l = QVBoxLayout(events_panel)
        ev_l.setContentsMargins(0, 0, 0, 0)
        ev_l.addWidget(QLabel("Events"))

        self._events_table = QTableWidget(0, 6)
        self._events_table.setHorizontalHeaderLabels(
            ["event_id", "publicId", "time", "stations", "done", "complete"]
        )
        self._events_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._events_table.itemSelectionChanged.connect(self._on_event_selected)
        ev_l.addWidget(self._events_table)

        stations_panel = QWidget()
        st_l = QVBoxLayout(stations_panel)
        st_l.setContentsMargins(0, 0, 0, 0)
        self._stations_header = QLabel("Stations (current event)")
        st_l.addWidget(self._stations_header)
        self._stations_table = QTableWidget(0, 9)
        self._stations_table.setHorizontalHeaderLabels(
            [
                "net",
                "sta",
                "chans",
                "P_t",
                "P_pol",
                "P_amp",
                "S_t",
                "S_amp",
                "skip",
            ]
        )
        self._stations_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._stations_table.itemSelectionChanged.connect(self._on_station_selected)
        self._stations_table.itemChanged.connect(self._on_station_item_changed)
        st_l.addWidget(self._stations_table)

        left_split.addWidget(events_panel)
        left_split.addWidget(stations_panel)
        left_split.setStretchFactor(0, 1)
        left_split.setStretchFactor(1, 2)
        left_split.setSizes([260, 520])

        main_split.addWidget(left_split)

        # Right: pick controls + waveforms
        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(0, 0, 0, 0)

        # Top controls (kept above waveforms to avoid getting cut off)
        top_controls = QWidget()
        g = QGridLayout(top_controls)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(4)

        self._p_label = QLabel("P: (click)   S: (click)")
        self._p_label.setMinimumWidth(200)

        self._phase = QComboBox()
        self._phase.addItems(["P", "S"])
        self._phase.currentTextChanged.connect(self._on_phase_changed)

        self._polarity = QComboBox()
        self._polarity.addItems(["?", "U", "D"])

        self._confidence = QComboBox()
        self._confidence.addItems(["good", "fair", "poor"])

        self._horiz_mode = QComboBox()
        self._horiz_mode.addItems(["NE", "RT"])
        self._horiz_mode.currentTextChanged.connect(self._on_horiz_mode_changed)

        # S-component selector for S-wave amplitude measurement
        self._s_component = QComboBox()
        self._s_component.addItems(["Auto", "SH (Transverse)", "Horizontal Mag"])
        self._s_component.setToolTip(
            "S-wave component for amplitude measurement:\n"
            "Auto = SH when RT mode active, else Horizontal Mag\n"
            "SH (Transverse) = T component (preferred for focal mechanisms)\n"
            "Horizontal Mag = √(N²+E²) (used when no back-azimuth)"
        )

        self._save_btn = QPushButton("Save Pick")
        self._save_btn.clicked.connect(self._on_save)

        # Row 0: picking essentials
        g.addWidget(QLabel("Arrival:"), 0, 0)
        g.addWidget(self._p_label, 0, 1)
        g.addWidget(QLabel("Phase:"), 0, 2)
        g.addWidget(self._phase, 0, 3)
        g.addWidget(QLabel("Polarity:"), 0, 4)
        g.addWidget(self._polarity, 0, 5)
        g.addWidget(QLabel("Confidence:"), 0, 6)
        g.addWidget(self._confidence, 0, 7)
        g.addWidget(self._save_btn, 0, 8)

        # Row 1: viewing controls
        g.addWidget(QLabel("Horiz:"), 1, 0)
        g.addWidget(self._horiz_mode, 1, 1)
        self._s_comp_label = QLabel("S-Comp:")
        g.addWidget(self._s_comp_label, 1, 2)
        g.addWidget(self._s_component, 1, 3)

        self._polarity_only_chk = QCheckBox("Polarity only")
        self._polarity_only_chk.setToolTip(
            "Hide amplitude picking and S-phase controls. Use P-polarity data only for focal mechanisms."
        )
        self._polarity_only_chk.toggled.connect(self._on_polarity_only_toggled)
        g.addWidget(self._polarity_only_chk, 1, 4, 1, 2)

        g.setColumnStretch(9, 1)

        r.addWidget(top_controls)

        self._viewer = WaveformViewer()
        self._viewer.arrival_picked.connect(self._on_arrival_picked)
        r.addWidget(self._viewer, 1)

        # Status area below waveforms (wrap long text instead of clipping)
        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        r.addWidget(self._progress)

        self._amp_label = QLabel("Amps: (computed on Save)")
        self._amp_label.setWordWrap(True)
        r.addWidget(self._amp_label)

        # Advanced: amplitude window settings (collapsed by default to save space)
        self._amp_group = QGroupBox("Amplitude windows")
        self._amp_group.setCheckable(True)
        self._amp_group.setChecked(False)

        amp_group_layout = QVBoxLayout(self._amp_group)
        amp_group_layout.setContentsMargins(0, 0, 0, 0)

        amp_body = QWidget()
        amp_body.setVisible(False)
        amp_group_layout.addWidget(amp_body)

        def on_amp_toggle(checked: bool) -> None:
            amp_body.setVisible(bool(checked))

        self._amp_group.toggled.connect(on_amp_toggle)

        ag = QGridLayout(amp_body)
        ag.setContentsMargins(0, 0, 0, 0)
        ag.setHorizontalSpacing(6)
        ag.setVerticalSpacing(4)

        # Window-based amplitude measurement controls (seconds relative to pick).
        self._p_sig0 = QDoubleSpinBox()
        self._p_sig0.setRange(-60.0, 60.0)
        self._p_sig0.setDecimals(2)
        self._p_sig0.setValue(0.0)
        self._p_sig1 = QDoubleSpinBox()
        self._p_sig1.setRange(-60.0, 60.0)
        self._p_sig1.setDecimals(2)
        self._p_sig1.setValue(1.0)
        self._p_noise0 = QDoubleSpinBox()
        self._p_noise0.setRange(-60.0, 60.0)
        self._p_noise0.setDecimals(2)
        self._p_noise0.setValue(-3.0)
        self._p_noise1 = QDoubleSpinBox()
        self._p_noise1.setRange(-60.0, 60.0)
        self._p_noise1.setDecimals(2)
        self._p_noise1.setValue(-1.0)

        self._s_sig0 = QDoubleSpinBox()
        self._s_sig0.setRange(-60.0, 60.0)
        self._s_sig0.setDecimals(2)
        self._s_sig0.setValue(0.0)
        self._s_sig1 = QDoubleSpinBox()
        self._s_sig1.setRange(-60.0, 60.0)
        self._s_sig1.setDecimals(2)
        self._s_sig1.setValue(2.0)
        self._s_noise0 = QDoubleSpinBox()
        self._s_noise0.setRange(-60.0, 60.0)
        self._s_noise0.setDecimals(2)
        self._s_noise0.setValue(-3.0)
        self._s_noise1 = QDoubleSpinBox()
        self._s_noise1.setRange(-60.0, 60.0)
        self._s_noise1.setDecimals(2)
        self._s_noise1.setValue(-1.0)

        for w in [
            self._p_sig0,
            self._p_sig1,
            self._p_noise0,
            self._p_noise1,
            self._s_sig0,
            self._s_sig1,
            self._s_noise0,
            self._s_noise1,
        ]:
            w.setFixedWidth(70)

        ag.addWidget(QLabel("P signal (s):"), 0, 0)
        ag.addWidget(self._p_sig0, 0, 1)
        ag.addWidget(QLabel(".."), 0, 2)
        ag.addWidget(self._p_sig1, 0, 3)
        ag.addWidget(QLabel("noise (s):"), 0, 4)
        ag.addWidget(self._p_noise0, 0, 5)
        ag.addWidget(QLabel(".."), 0, 6)
        ag.addWidget(self._p_noise1, 0, 7)

        ag.addWidget(QLabel("S signal (s):"), 1, 0)
        ag.addWidget(self._s_sig0, 1, 1)
        ag.addWidget(QLabel(".."), 1, 2)
        ag.addWidget(self._s_sig1, 1, 3)
        ag.addWidget(QLabel("noise (s):"), 1, 4)
        ag.addWidget(self._s_noise0, 1, 5)
        ag.addWidget(QLabel(".."), 1, 6)
        ag.addWidget(self._s_noise1, 1, 7)
        ag.setColumnStretch(8, 1)

        r.addWidget(self._amp_group)

        main_split.addWidget(right)
        main_split.setStretchFactor(0, 1)
        main_split.setStretchFactor(1, 2)
        main_split.setSizes([420, 880])

        # Avoid extra stretch; the splitter should fill the space.

    def set_context(
        self,
        project_dir: Path,
        events: list[Event],
        event: Event | None,
        raw_mseed: Path | None,
        base_mseed: Path | None,
        stationxml: Path | None,
        stations: list[StationChannel] | None,
    ) -> None:
        self._ctx.project_dir = project_dir
        self._ctx.events = events
        self._ctx.event = event
        self._ctx.raw_mseed = raw_mseed
        self._ctx.base_mseed = base_mseed
        self._ctx.stationxml = stationxml
        self._ctx.stations = stations

        # Populate once (or if count differs).
        if self._events_table.rowCount() != len(events):
            self._populate_events(events)

        if event is not None:
            self._select_event_row(event.event_id)

        # Prefer base processed for picking, fall back to raw.
        mseed_path = base_mseed or raw_mseed
        if mseed_path is not None:
            self._viewer.load_mseed(mseed_path)
        else:
            self._viewer.clear()

        # Anchor x-axis to event origin so picks line up.
        self._viewer.set_reference_time(event.origin_time_utc if event else None)

        # Reset per-event interactive state when switching context.
        self._arrival_by_phase = {"P": None, "S": None}
        self._amp_metrics_by_phase = {"P": None, "S": None}
        self._update_arrival_label()

        self._refresh_tables()
        # Ensure viewer state matches UI.
        self._viewer.set_active_phase(self._phase.currentText())
        self._viewer.set_horizontal_mode(self._horiz_mode.currentText())

    def set_station(self, network: str, station: str) -> None:
        """Select a station from an external tab (e.g., Download)."""
        self._current_station = (network, station)
        # Try to select the row in the table if present.
        for row in range(self._stations_table.rowCount()):
            net_item = self._stations_table.item(row, 0)
            sta_item = self._stations_table.item(row, 1)
            if not net_item or not sta_item:
                continue
            if net_item.text() == network and sta_item.text() == station:
                self._stations_table.selectRow(row)
                self._stations_table.setCurrentCell(row, 0)
                break
        self._viewer.set_station(network, station)
        self._update_back_azimuth_for_station(network, station)
        self._load_existing_picks_for_station(network, station)

    def _on_horiz_mode_changed(self, mode: str) -> None:
        self._viewer.set_horizontal_mode(mode)

    def _populate_events(self, events: list[Event]) -> None:
        self._events_table.setRowCount(0)
        for ev in events:
            r = self._events_table.rowCount()
            self._events_table.insertRow(r)
            self._events_table.setItem(r, 0, QTableWidgetItem(ev.event_id))
            self._events_table.setItem(r, 1, QTableWidgetItem(ev.public_id))
            self._events_table.setItem(
                r, 2, QTableWidgetItem(ev.origin_time_utc.isoformat())
            )
            self._events_table.setItem(r, 3, QTableWidgetItem(""))
            self._events_table.setItem(r, 4, QTableWidgetItem(""))
            self._events_table.setItem(r, 5, QTableWidgetItem(""))
        self._events_table.resizeColumnsToContents()

    def _select_event_row(self, event_id: str) -> None:
        self._suppress_event_request = True
        try:
            for row in range(self._events_table.rowCount()):
                item = self._events_table.item(row, 0)
                if item and item.text() == event_id:
                    self._events_table.selectRow(row)
                    self._events_table.setCurrentCell(row, 0)
                    return
        finally:
            self._suppress_event_request = False

    def _on_event_selected(self) -> None:
        rows = self._events_table.selectionModel().selectedRows()
        if not rows:
            return
        event_id_item = self._events_table.item(rows[0].row(), 0)
        if not event_id_item:
            return
        if self._suppress_event_request:
            return
        self.event_requested.emit(event_id_item.text())

    def _on_station_selected(self) -> None:
        rows = self._stations_table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        net_item = self._stations_table.item(row, 0)
        sta_item = self._stations_table.item(row, 1)
        if not net_item or not sta_item:
            return
        net = net_item.text()
        sta = sta_item.text()

        waveform_set = set(self._viewer.list_stations())
        if (net, sta) not in waveform_set:
            QMessageBox.information(
                self,
                "No waveforms",
                "No waveforms for this station are present in the current MiniSEED file.",
            )
            return

        self._current_station = (net, sta)
        self._viewer.set_station(net, sta)
        self._update_back_azimuth_for_station(net, sta)

        self._load_existing_picks_for_station(net, sta)

    def _load_existing_picks_for_station(self, network: str, station: str) -> None:
        """Load any saved picks for (event, station) into the UI/viewer."""
        if not self._ctx.project_dir or not self._ctx.event:
            return

        try:
            df = load_picks_df(self._ctx.project_dir)
        except Exception:  # noqa: BLE001
            return

        df = df.copy()
        df["event_id"] = df["event_id"].astype(str)
        df["network"] = df["network"].astype(str)
        df["station"] = df["station"].astype(str)
        df["phase"] = df["phase"].astype(str).str.upper().replace({"": "P"})

        df = df.loc[
            (df["event_id"] == self._ctx.event.event_id)
            & (df["network"] == network)
            & (df["station"] == station),
            :,
        ].copy()

        def parse_dt(val: object) -> UTCDateTime | None:
            s = str(val or "").strip()
            if not s:
                return None
            try:
                return UTCDateTime(s)
            except Exception:  # noqa: BLE001
                return None

        p_time = None
        s_time = None
        for ph in ["P", "S"]:
            row = df.loc[df["phase"] == ph, :]
            if row.empty:
                self._arrival_by_phase[ph] = None
                self._amp_metrics_by_phase[ph] = None
                continue
            r0 = row.iloc[0]
            t = parse_dt(r0.get("tP_utc"))
            self._arrival_by_phase[ph] = t
            if ph == "P":
                p_time = t
            else:
                s_time = t

            # Restore window-based amplitude metrics if present.
            sig = r0.get("signal_amp")
            noise = r0.get("noise_amp")
            try:
                sig_f = (
                    float(sig) if sig is not None and str(sig).strip() != "" else None
                )
            except Exception:  # noqa: BLE001
                sig_f = None
            try:
                noise_f = (
                    float(noise)
                    if noise is not None and str(noise).strip() != ""
                    else None
                )
            except Exception:  # noqa: BLE001
                noise_f = None
            if sig_f is not None or noise_f is not None:
                self._amp_metrics_by_phase[ph] = {
                    "signal_amp": sig_f,
                    "noise_amp": noise_f,
                    "method": str(r0.get("amp_method") or "max_abs"),
                    "target": str(r0.get("amp_target") or ("Z" if ph == "P" else "H")),
                    "band_fmin_hz": r0.get("amp_band_fmin_hz"),
                    "band_fmax_hz": r0.get("amp_band_fmax_hz"),
                }
            else:
                self._amp_metrics_by_phase[ph] = None

        self._update_arrival_label()
        self._viewer.set_manual_arrivals(p_time, s_time)

        self._update_amp_label_from_state()

    def _update_arrival_label(self) -> None:
        p = self._arrival_by_phase.get("P")
        s = self._arrival_by_phase.get("S")
        p_txt = p.isoformat() if isinstance(p, UTCDateTime) else "(click)"
        s_txt = s.isoformat() if isinstance(s, UTCDateTime) else "(click)"
        self._p_label.setText(f"P: {p_txt}   S: {s_txt}")

    def _on_arrival_picked(self, phase: str, t_utc: object) -> None:
        ph = (phase or "P").upper().strip()
        if ph not in {"P", "S"}:
            ph = "P"
        self._arrival_by_phase[ph] = (
            UTCDateTime(t_utc) if isinstance(t_utc, datetime) else None
        )
        self._update_arrival_label()

        # Update viewer to show the pick
        p_time = self._arrival_by_phase.get("P")
        s_time = self._arrival_by_phase.get("S")
        self._viewer.set_manual_arrivals(p_time, s_time)

    def _update_amp_label_from_state(self) -> None:
        def fmt(ph: str) -> str:
            d = self._amp_metrics_by_phase.get(ph)
            if not isinstance(d, dict):
                return "n/a"
            sig = d.get("signal_amp")
            noi = d.get("noise_amp")
            try:
                sig_f = float(sig) if sig is not None else None
                noi_f = float(noi) if noi is not None else None
            except Exception:
                sig_f = None
                noi_f = None

            if sig_f is None or noi_f is None or noi_f == 0.0:
                return "n/a"
            try:
                snr = sig_f / noi_f
            except Exception:
                snr = 0.0
            return f"sig={sig_f:.4g} noise={noi_f:.4g} snr={snr:.2f}"

        self._amp_label.setText(f"Amps (bandpass): P[{fmt('P')}]  S[{fmt('S')}]")

    def _confidence_weight(self) -> float:
        conf = self._confidence.currentText()
        if conf == "good":
            return 1.0
        if conf == "fair":
            return 0.6
        return 0.3

    def _amp_windows_s(
        self, phase: str
    ) -> tuple[tuple[float, float], tuple[float, float]]:
        p = (phase or "P").upper().strip()
        if p == "S":
            sig0 = float(self._s_sig0.value())
            sig1 = float(self._s_sig1.value())
            n0 = float(self._s_noise0.value())
            n1 = float(self._s_noise1.value())
        else:
            sig0 = float(self._p_sig0.value())
            sig1 = float(self._p_sig1.value())
            n0 = float(self._p_noise0.value())
            n1 = float(self._p_noise1.value())

        sig = (min(sig0, sig1), max(sig0, sig1))
        noise = (min(n0, n1), max(n0, n1))
        return noise, sig

    def _station_latlon(self, network: str, station: str) -> tuple[float, float] | None:
        if self._ctx.stations:
            for sc in self._ctx.stations:
                if sc.network == network and sc.station == station:
                    return (float(sc.latitude), float(sc.longitude))

        if not self._ctx.stationxml:
            return None
        try:
            from obspy import read_inventory
        except Exception:  # noqa: BLE001
            return None

        try:
            if self._inv_cache is None or self._inv_cache_path != self._ctx.stationxml:
                self._inv_cache = read_inventory(str(self._ctx.stationxml))
                self._inv_cache_path = self._ctx.stationxml
            inv = self._inv_cache
            sel = inv.select(network=network, station=station)
            for net in sel:
                for sta in net:
                    # Prefer station-level coordinates when present.
                    try:
                        if sta.latitude is not None and sta.longitude is not None:
                            return (float(sta.latitude), float(sta.longitude))
                    except Exception:
                        pass
                    for cha in sta:
                        return (float(cha.latitude), float(cha.longitude))
        except Exception:  # noqa: BLE001
            return None

        return None

    def _update_back_azimuth_for_station(self, network: str, station: str) -> None:
        if not self._ctx.event:
            self._viewer.set_back_azimuth_deg(None)
            return
        latlon = self._station_latlon(network, station)
        if latlon is None:
            self._viewer.set_back_azimuth_deg(None)
            return
        lat, lon = latlon
        self._viewer.set_back_azimuth_from_latlon(
            float(self._ctx.event.latitude),
            float(self._ctx.event.longitude),
            float(lat),
            float(lon),
        )

    def _refresh_tables(self) -> None:
        if not self._ctx.project_dir or not self._ctx.events:
            return

        picks_df = load_picks_df(self._ctx.project_dir)
        picks_df["event_id"] = picks_df["event_id"].astype(str)

        status_df = load_station_status_df(self._ctx.project_dir)
        status_df["event_id"] = status_df["event_id"].astype(str)
        skipped_set: set[tuple[str, str]] = set()
        if self._ctx.event is not None and not status_df.empty:
            ev_id = self._ctx.event.event_id
            s = status_df.loc[
                (status_df["event_id"] == ev_id) & (status_df["is_skipped"] == True),
                :,
            ]
            skipped_set = {
                (str(r.get("network") or ""), str(r.get("station") or ""))
                for _, r in s.iterrows()
            }

        # Stations shown: prefer discovered stations (so missing-data stations are visible).
        waveform_stations = self._viewer.list_stations()
        waveform_set = set(waveform_stations)
        discovered_stations = (
            sorted({(s.network, s.station) for s in self._ctx.stations})
            if self._ctx.stations
            else []
        )
        stations = discovered_stations if discovered_stations else waveform_stations

        if discovered_stations:
            missing = len([s for s in discovered_stations if s not in waveform_set])
            self._stations_header.setText(
                f"Stations (available waveforms: {len(waveform_stations)} / discovered: {len(discovered_stations)} / missing data: {missing})"
            )
        else:
            self._stations_header.setText(
                f"Stations (available waveforms: {len(waveform_stations)})"
            )

        self._populate_station_rows(stations, waveform_set, picks_df, skipped_set)

        # Update event progress: picked stations vs stations with data.
        event_station_sets = self._event_station_sets_from_cache(
            self._ctx.project_dir, self._ctx.events
        )
        self._update_event_rows(
            self._ctx.events, picks_df, event_station_sets, status_df
        )

    def _populate_station_rows(
        self, stations, waveform_set, picks_df, skipped_set: set[tuple[str, str]]
    ) -> None:
        self._stations_table.setRowCount(0)

        event_id = self._ctx.event.event_id if self._ctx.event else None
        ev_picks = picks_df
        if event_id is not None and not ev_picks.empty:
            ev_picks = ev_picks.loc[
                ev_picks["event_id"].astype(str) == event_id, :
            ].copy()

        def is_valid_pick(row) -> bool:
            t = str(row.get("tP_utc") or "").strip()
            if not t:
                return False
            try:
                UTCDateTime(t)
            except Exception:  # noqa: BLE001
                return False
            pol = str(row.get("polarity") or "?").upper().strip()
            return pol in {"U", "D", "?"}

        # Latest valid picks per (net, sta) for P and S.
        latest: dict[tuple[str, str], dict[str, object]] = {}
        if event_id is not None and not ev_picks.empty:
            ev_picks = ev_picks.copy()
            # Parse ISO times best-effort.
            ev_picks["_t"] = ev_picks["tP_utc"].astype(str)
            for _, row in ev_picks.iterrows():
                if not is_valid_pick(row):
                    continue
                net = str(row.get("network") or "")
                sta = str(row.get("station") or "")
                if not net or not sta:
                    continue
                phase = str(row.get("phase") or "P").upper().strip() or "P"
                key = (net, sta)
                cur = latest.get(key) or {}
                if phase == "P":
                    cur.update(
                        {
                            "p_t": str(row.get("tP_utc") or ""),
                            "p_pol": str(row.get("polarity") or "?"),
                            "p_amp": str(row.get("signal_amp") or ""),
                        }
                    )
                elif phase == "S":
                    cur.update(
                        {
                            "s_t": str(row.get("tP_utc") or ""),
                            "s_amp": str(row.get("signal_amp") or ""),
                        }
                    )
                latest[key] = cur

        # Rebuild station table to show channels + P and S status + skip.
        self._stations_table.setColumnCount(9)
        self._stations_table.setHorizontalHeaderLabels(
            [
                "net",
                "sta",
                "chans",
                "P_t",
                "P_pol",
                "P_amp",
                "S_t",
                "S_amp",
                "skip",
            ]
        )

        self._suppress_station_item_changed = True
        self._stations_table.blockSignals(True)
        try:
            for net, sta in stations:
                r = self._stations_table.rowCount()
                self._stations_table.insertRow(r)
                self._stations_table.setItem(r, 0, QTableWidgetItem(net))
                self._stations_table.setItem(r, 1, QTableWidgetItem(sta))

                has_data = (net, sta) in waveform_set
                chans = self._viewer.list_channels(net, sta) if has_data else []
                self._stations_table.setItem(r, 2, QTableWidgetItem(",".join(chans)))

                info = latest.get((net, sta))
                if info is None:
                    for c in range(3, 8):
                        self._stations_table.setItem(r, c, QTableWidgetItem(""))
                else:
                    self._stations_table.setItem(
                        r, 3, QTableWidgetItem(str(info.get("p_t") or ""))
                    )
                    self._stations_table.setItem(
                        r, 4, QTableWidgetItem(str(info.get("p_pol") or ""))
                    )
                    self._stations_table.setItem(
                        r, 5, QTableWidgetItem(str(info.get("p_amp") or ""))
                    )
                    self._stations_table.setItem(
                        r, 6, QTableWidgetItem(str(info.get("s_t") or ""))
                    )
                    self._stations_table.setItem(
                        r, 7, QTableWidgetItem(str(info.get("s_amp") or ""))
                    )

                skip_item = QTableWidgetItem("")
                skip_item.setFlags(
                    Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable
                )
                skip_item.setCheckState(
                    Qt.Checked if (net, sta) in skipped_set else Qt.Unchecked
                )
                self._stations_table.setItem(r, 8, skip_item)

        finally:
            self._stations_table.blockSignals(False)
            self._suppress_station_item_changed = False

        self._stations_table.resizeColumnsToContents()

        # Progress counts stations that are either picked OR explicitly skipped.
        completed = sum(
            1
            for net, sta in stations
            if (net, sta) in waveform_set
            and (latest.get((net, sta), {}).get("p_t") or ((net, sta) in skipped_set))
        )
        total = len([1 for net, sta in stations if (net, sta) in waveform_set])
        self._progress.setRange(0, max(total, 1))
        self._progress.setValue(completed)

    def _update_event_rows(
        self, events: list[Event], picks_df, station_sets, status_df
    ) -> None:
        # precompute picked unique (event_id, net, sta)
        picked_by_event: dict[str, set[tuple[str, str]]] = {}
        if not picks_df.empty:
            for _, row in picks_df.iterrows():
                phase = str(row.get("phase") or "P").upper().strip() or "P"
                if phase != "P":
                    continue
                eid = str(row.get("event_id") or "")
                net = str(row.get("network") or "")
                sta = str(row.get("station") or "")
                t = str(row.get("tP_utc") or "").strip()
                if not t:
                    continue
                try:
                    UTCDateTime(t)
                except Exception:  # noqa: BLE001
                    continue
                pol = str(row.get("polarity") or "?").upper().strip()
                if pol not in {"U", "D", "?"}:
                    continue
                if not eid or not net or not sta:
                    continue
                picked_by_event.setdefault(eid, set()).add((net, sta))

        skipped_by_event: dict[str, set[tuple[str, str]]] = {}
        if status_df is not None and not getattr(status_df, "empty", True):
            try:
                s = status_df.copy()
                s["event_id"] = s["event_id"].astype(str)
                for _, row in s.iterrows():
                    if not bool(row.get("is_skipped")):
                        continue
                    eid = str(row.get("event_id") or "")
                    net = str(row.get("network") or "")
                    sta = str(row.get("station") or "")
                    if eid and net and sta:
                        skipped_by_event.setdefault(eid, set()).add((net, sta))
            except Exception:
                skipped_by_event = {}

        for row in range(self._events_table.rowCount()):
            event_id_item = self._events_table.item(row, 0)
            if not event_id_item:
                continue
            eid = event_id_item.text()
            expected = station_sets.get(eid, set())
            total = len(expected)
            picked_set = picked_by_event.get(eid, set())
            skipped_set = skipped_by_event.get(eid, set())
            done = len(picked_set.union(skipped_set))
            complete = (
                "yes"
                if (total > 0 and expected.issubset(picked_set.union(skipped_set)))
                else "no"
            )
            self._events_table.setItem(
                row, 3, QTableWidgetItem(str(total) if total else "")
            )
            self._events_table.setItem(
                row, 4, QTableWidgetItem(str(done) if done else "")
            )
            self._events_table.setItem(
                row, 5, QTableWidgetItem(complete if total else "")
            )
        self._events_table.resizeColumnsToContents()

    def _on_station_item_changed(self, item: QTableWidgetItem) -> None:
        if self._suppress_station_item_changed:
            return
        if not self._ctx.project_dir or not self._ctx.event:
            return
        if item.column() != 8:
            return
        row = item.row()
        net_item = self._stations_table.item(row, 0)
        sta_item = self._stations_table.item(row, 1)
        if not net_item or not sta_item:
            return
        net = net_item.text()
        sta = sta_item.text()
        is_skipped = item.checkState() == Qt.Checked
        upsert_station_skipped(
            self._ctx.project_dir,
            self._ctx.event.event_id,
            net,
            sta,
            is_skipped,
        )
        self._refresh_tables()
        self.picks_updated.emit()

    def _on_skip_station(self) -> None:
        if not self._ctx.project_dir or not self._ctx.event:
            return
        if not self._current_station:
            QMessageBox.information(
                self, "No station", "Select a station to skip in the station table."
            )
            return
        net, sta = self._current_station
        upsert_station_skipped(
            self._ctx.project_dir,
            self._ctx.event.event_id,
            net,
            sta,
            True,
        )
        self._refresh_tables()
        self.picks_updated.emit()
        self._select_next_unpicked_station()

    def _select_next_unpicked_station(self) -> None:
        """Advance to the next station with data that isn't picked or skipped."""
        row_count = self._stations_table.rowCount()
        if row_count <= 0:
            return

        cur_rows = self._stations_table.selectionModel().selectedRows()
        cur_row = cur_rows[0].row() if cur_rows else -1

        waveform_set = set(self._viewer.list_stations())

        for off in range(1, row_count + 1):
            r = (cur_row + off) % row_count
            net_item = self._stations_table.item(r, 0)
            sta_item = self._stations_table.item(r, 1)
            if not net_item or not sta_item:
                continue
            net = net_item.text()
            sta = sta_item.text()
            if (net, sta) not in waveform_set:
                continue

            p_t_item = self._stations_table.item(r, 3)
            p_t = p_t_item.text().strip() if p_t_item else ""

            skip_item = self._stations_table.item(r, 8)
            is_skipped = skip_item is not None and skip_item.checkState() == Qt.Checked

            if p_t or is_skipped:
                continue

            self._stations_table.selectRow(r)
            self._stations_table.setCurrentCell(r, 0)
            return

    def _event_station_sets_from_cache(
        self, project_dir: Path, events: list[Event]
    ) -> dict[str, set[tuple[str, str]]]:
        """Best-effort expected station set per event using cached MSEED headers."""

        try:
            from obspy import read  # local import; only available in conda env
        except Exception:  # noqa: BLE001
            return {}

        sets: dict[str, set[tuple[str, str]]] = {}
        for ev in events:
            # Prefer base processed if present.
            base_dir = (
                project_dir / "cache" / "waveforms" / "base_processed" / ev.event_id
            )
            raw_dir = project_dir / "cache" / "waveforms" / "raw" / ev.event_id

            mseed = None
            if base_dir.exists():
                files = sorted(
                    base_dir.glob("*.mseed"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if files:
                    mseed = files[0]
            if mseed is None and raw_dir.exists():
                files = sorted(
                    raw_dir.glob("*.mseed"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if files:
                    mseed = files[0]
            if mseed is None:
                sets[ev.event_id] = set()
                continue

            try:
                st = read(str(mseed), headonly=True)
            except Exception:  # noqa: BLE001
                sets[ev.event_id] = set()
                continue

            pairs: set[tuple[str, str]] = set()
            for tr in st:
                net = str(getattr(tr.stats, "network", "") or "")
                sta = str(getattr(tr.stats, "station", "") or "")
                if net and sta:
                    pairs.add((net, sta))
            sets[ev.event_id] = pairs

        return sets

    def _on_save(self) -> None:
        if not self._ctx.project_dir or not self._ctx.event:
            QMessageBox.warning(
                self, "No project", "Load a project and select an event."
            )
            return
        if not self._current_station:
            QMessageBox.warning(
                self, "No station", "Select a station in the station table."
            )
            return

        phase = self._phase.currentText().upper().strip() or "P"
        if phase not in {"P", "S"}:
            phase = "P"

        t_arr = self._arrival_by_phase.get(phase)
        if not isinstance(t_arr, UTCDateTime):
            QMessageBox.warning(
                self,
                f"No {phase} pick",
                f"Click on a trace to set a {phase} arrival time.",
            )
            return

        # S-P time validation for S picks
        if phase == "S":
            p_time = self._arrival_by_phase.get("P")
            if isinstance(p_time, UTCDateTime) and isinstance(t_arr, UTCDateTime):
                sp_time = float(t_arr.timestamp - p_time.timestamp)
                # Minimum S-P time: ~1 second (empirical for local events)
                # Maximum S-P time depends on distance but typically < 100s for local
                if sp_time < 1.0:
                    QMessageBox.warning(
                        self,
                        "Invalid S pick",
                        f"S-P time ({sp_time:.2f}s) is too short. "
                        "S arrival should be at least 1 second after P. "
                        "Please verify your picks.",
                    )
                    return
            else:
                QMessageBox.warning(
                    self,
                    "No P pick",
                    "Cannot save S pick without a corresponding P pick. "
                    "Please set P arrival first.",
                )
                return

        net, sta = self._current_station
        # P should always be associated with Z channel for SKHASH matching.
        if phase == "P":
            chan = self._viewer.selected_channel("Z") or "BHZ"
        else:
            # S channel is not used by current SKHASH export; keep a stable, real channel id.
            chan = (
                self._viewer.selected_channel("N")
                or self._viewer.selected_channel("E")
                or ""
            )

        pol = self._polarity.currentText()

        signed_w = 0.0
        if phase == "P":
            w = self._confidence_weight()
            signed_w = w if pol == "U" else (-w if pol == "D" else 0.0)
        else:
            # S picks do not carry polarity.
            pol = "?"

        # Compute window-based amplitudes from the currently displayed traces.
        if self._polarity_only_chk.isChecked():
            metrics: dict[str, object] = {}
        else:
            noise_win_s, signal_win_s = self._amp_windows_s(phase)
            # Use RMS method for more robust S/P amplitude ratios
            # (less sensitive to single-sample outliers than peak amplitude)
            # Get S-component selection for S-wave amplitude measurement
            s_component_map = {
                "Auto": "auto",
                "SH (Transverse)": "sh",
                "Horizontal Mag": "h",
            }
            s_comp = s_component_map.get(self._s_component.currentText(), "auto")
            metrics = self._viewer.compute_window_metrics(
                phase=phase,
                pick_time_utc=t_arr,
                noise_win_s=noise_win_s,
                signal_win_s=signal_win_s,
                method="rms",
                s_component=s_comp,
            )

            # Units sanity check: warn if amplitudes suggest raw counts instead of velocity
            signal_amp = cast(float | None, metrics.get("signal_amp"))
            if signal_amp is not None and signal_amp > 1.0:
                QMessageBox.warning(
                    self,
                    "Amplitude Units Warning",
                    f"Signal amplitude ({signal_amp:.2e}) is suspiciously large. "
                    "Expected units are velocity (m/s), which are typically 10⁻⁸ to 10⁻³ m/s. "
                    "Large values suggest the data may still be in raw instrument counts. "
                    "Please verify that instrument response removal was successful.",
                )

        pick_slot = self._viewer.pick_slot_for_phase(phase)
        pick_comp = self._viewer.slot_label(pick_slot)

        # When polarity-only mode is active, set all amplitude fields to None
        if self._polarity_only_chk.isChecked():
            pick = PolarityPick(
                phase=phase,
                event_id=self._ctx.event.event_id,
                public_id=self._ctx.event.public_id,
                network=net,
                station=sta,
                channel=chan,
                tP_utc=t_arr,
                polarity=pol,
                polarity_weight=float(abs(signed_w)),
                confidence=self._confidence.currentText() if phase == "P" else None,
                pick_comp=pick_comp,
                signal_amp=None,
                noise_amp=None,
                amp_method=None,
                amp_target=None,
                s_component=None,
                amp_band_fmin_hz=None,
                amp_band_fmax_hz=None,
                signal_win_start_s=None,
                signal_win_end_s=None,
                noise_win_start_s=None,
                noise_win_end_s=None,
            )
        else:
            band_fmin, band_fmax = self._viewer.current_bandpass_hz()
            noise_win_s, signal_win_s = self._amp_windows_s(phase)

            pick = PolarityPick(
                phase=phase,
                event_id=self._ctx.event.event_id,
                public_id=self._ctx.event.public_id,
                network=net,
                station=sta,
                channel=chan,
                tP_utc=t_arr,
                polarity=pol,
                polarity_weight=float(abs(signed_w)),
                confidence=self._confidence.currentText() if phase == "P" else None,
                pick_comp=pick_comp,
                signal_amp=cast(float | None, metrics.get("signal_amp")),
                noise_amp=cast(float | None, metrics.get("noise_amp")),
                amp_method=str(metrics.get("method") or "max_abs"),
                amp_target=str(metrics.get("target") or ("Z" if phase == "P" else "H")),
                s_component=str(metrics.get("s_component")) if phase == "S" else None,
                amp_band_fmin_hz=float(band_fmin),
                amp_band_fmax_hz=float(band_fmax),
                signal_win_start_s=float(signal_win_s[0]),
                signal_win_end_s=float(signal_win_s[1]),
                noise_win_start_s=float(noise_win_s[0]),
                noise_win_end_s=float(noise_win_s[1]),
            )

        out_path = upsert_polarity_pick(self._ctx.project_dir, pick)
        QMessageBox.information(self, "Saved", f"Saved pick to {out_path}")
        # Update UI amp label immediately.
        self._amp_metrics_by_phase[phase] = metrics
        self._update_amp_label_from_state()
        self._refresh_tables()
        self.picks_updated.emit()

    def _on_phase_changed(self, phase: str) -> None:
        p = (phase or "P").upper()
        is_p = p == "P"
        self._polarity.setEnabled(is_p)
        self._confidence.setEnabled(is_p)
        self._viewer.set_active_phase(p)

    def _on_polarity_only_toggled(self, checked: bool) -> None:
        """Toggle polarity-only mode: hide amplitude and S-phase controls."""
        if checked:
            # Force phase to P
            self._phase.setCurrentText("P")

            # Hide S from phase dropdown
            s_index = self._phase.findText("S")
            if s_index != -1:
                self._phase.removeItem(s_index)

            # Hide S-Comp label and combo
            self._s_comp_label.setVisible(False)
            self._s_component.setVisible(False)

            # Hide amplitude windows group
            self._amp_group.setVisible(False)

            # Hide amp label
            self._amp_label.setVisible(False)

            # Hide table columns (P_amp=5, S_t=6, S_amp=7)
            self._stations_table.setColumnHidden(5, True)
            self._stations_table.setColumnHidden(6, True)
            self._stations_table.setColumnHidden(7, True)
        else:
            # Restore S to phase dropdown (only if not already present)
            if self._phase.findText("S") == -1:
                self._phase.addItem("S")

            # Show all hidden widgets
            self._s_comp_label.setVisible(True)
            self._s_component.setVisible(True)
            self._amp_group.setVisible(True)
            self._amp_label.setVisible(True)

            # Show table columns
            self._stations_table.setColumnHidden(5, False)
            self._stations_table.setColumnHidden(6, False)
            self._stations_table.setColumnHidden(7, False)
