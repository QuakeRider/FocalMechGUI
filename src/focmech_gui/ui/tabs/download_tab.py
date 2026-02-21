from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import cast

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QDialog,
    QSplitter,
)

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.infra.credentials import load_earthscope_credentials
from focmech_gui.infra.task_runner import TaskRunner
from focmech_gui.services.station_discovery import (
    StationDiscoveryConfig,
    discover_station_channels,
)
from focmech_gui.services.waveforms import WaveformDownloadConfig, download_event_data
from focmech_gui.ui.auth_dialog import AuthDialog


@dataclass
class DownloadState:
    project_dir: Path | None = None
    events: list[Event] | None = None
    selected_event: Event | None = None
    stations: list[StationChannel] | None = None


class DownloadTab(QWidget):
    event_changed = Signal(object)  # Event | None
    stations_changed = Signal(object)  # list[StationChannel]
    station_selected = Signal(str, str)  # network, station
    raw_available = Signal(object)  # dict with raw_mseed, stationxml

    def __init__(
        self,
        runner: TaskRunner,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._runner = runner
        self._active_task = None
        self._state = DownloadState()
        self._earthscope_user: str | None = None
        self._earthscope_password: str | None = None
        self._earthscope_source: str = "none"
        self._downloaded_raw_mseed: Path | None = None
        self._downloaded_stationxml: Path | None = None

        # UI station rows map to grouped keys (net, sta, family).
        self._station_row_key: list[tuple[str, str, str]] = []

        self._build_ui()
        self._load_saved_auth()

    def _load_saved_auth(self) -> None:
        user, password = load_earthscope_credentials()
        self._earthscope_user = user
        self._earthscope_password = password
        if user and password:
            self._earthscope_source = "saved"
        elif user:
            self._earthscope_source = "saved-username-only"
        else:
            self._earthscope_source = "none"
        self._refresh_auth_label()

    def _refresh_auth_label(self) -> None:
        if self._earthscope_user and self._earthscope_password:
            self._auth_label.setText(f"{self._earthscope_user} (active)")
            return
        if self._earthscope_user:
            self._auth_label.setText(f"{self._earthscope_user} (username only)")
            return
        self._auth_label.setText("(no credentials)")

    def set_context(self, project_dir: Path, events: list[Event]) -> None:
        self._state.project_dir = project_dir
        self._state.events = events
        self._populate_events(events)
        self._download_all_btn.setEnabled(len(events) > 0)

    def select_event(self, event_id: str) -> None:
        """Programmatically select an event row by event_id."""
        for row in range(self._events_table.rowCount()):
            item = self._events_table.item(row, 0)
            if item and item.text() == event_id:
                self._events_table.selectRow(row)
                self._events_table.setCurrentCell(row, 0)
                return

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        header = QWidget()
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("Station Discovery + Download"))
        h.addStretch(1)
        layout.addWidget(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        splitter.setOpaqueResize(True)
        layout.addWidget(splitter, 1)

        # Left: events list
        left = QWidget()
        l = QVBoxLayout(left)
        l.addWidget(QLabel("Events"))
        self._events_table = QTableWidget(0, 7)
        self._events_table.setHorizontalHeaderLabels(
            ["event_id", "publicId", "time", "lat", "lon", "raw", "base"]
        )
        self._events_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._events_table.itemSelectionChanged.connect(self._on_event_selected)
        l.addWidget(self._events_table)
        splitter.addWidget(left)

        # Right: controls + station table
        right = QWidget()
        r = QVBoxLayout(right)

        cfg_row = QWidget()
        cfg = QHBoxLayout(cfg_row)
        cfg.setContentsMargins(0, 0, 0, 0)

        self._auth_btn = QPushButton("EarthScope Auth")
        self._auth_btn.clicked.connect(self._on_auth)
        cfg.addWidget(self._auth_btn)
        self._auth_label = QLabel("(no credentials)")
        cfg.addWidget(self._auth_label)

        cfg.addWidget(QLabel("Radius (km):"))
        self._radius_km = QSpinBox()
        self._radius_km.setRange(1, 1000)
        self._radius_km.setValue(100)
        cfg.addWidget(self._radius_km)

        cfg.addWidget(QLabel("Pre-pad (s):"))
        self._pad_before = QSpinBox()
        self._pad_before.setRange(0, 24 * 3600)
        self._pad_before.setValue(60)
        cfg.addWidget(self._pad_before)

        cfg.addWidget(QLabel("Post-pad (s):"))
        self._pad_after = QSpinBox()
        self._pad_after.setRange(0, 24 * 3600)
        self._pad_after.setValue(300)
        cfg.addWidget(self._pad_after)

        cfg.addWidget(QLabel("Station limit:"))
        self._max_stations = QSpinBox()
        self._max_stations.setRange(0, 500)
        self._max_stations.setValue(0)
        self._max_stations.setToolTip(
            "Limit number of unique stations downloaded per event. 0 means download all discovered stations."
        )
        cfg.addWidget(self._max_stations)

        cfg.addWidget(QLabel("Families:"))
        self._all_families = QCheckBox("All")
        self._all_families.setChecked(True)
        self._all_families.toggled.connect(self._on_all_families_toggled)
        cfg.addWidget(self._all_families)

        self._family_checks: dict[str, QCheckBox] = {}
        self._families_widget = QWidget()
        self._families_layout = QHBoxLayout(self._families_widget)
        self._families_layout.setContentsMargins(0, 0, 0, 0)
        cfg.addWidget(self._families_widget)

        self._discover_btn = QPushButton("Discover (Selected)")
        self._discover_btn.setEnabled(False)
        self._discover_btn.clicked.connect(self._on_discover)
        cfg.addWidget(self._discover_btn)

        self._download_btn = QPushButton("Download (Selected)")
        self._download_btn.setEnabled(False)
        self._download_btn.clicked.connect(self._on_download)
        cfg.addWidget(self._download_btn)

        self._reuse_stations = QCheckBox("Reuse station set")
        self._reuse_stations.setChecked(True)
        self._reuse_stations.setToolTip(
            "When downloading many events, reuse the last discovered station list."
        )
        cfg.addWidget(self._reuse_stations)

        self._download_all_btn = QPushButton("Download All Events")
        self._download_all_btn.setEnabled(False)
        self._download_all_btn.clicked.connect(self._on_download_all)
        cfg.addWidget(self._download_all_btn)

        cfg.addStretch(1)
        r.addWidget(cfg_row)

        self._stations_table = QTableWidget(0, 7)
        self._stations_table.setHorizontalHeaderLabels(
            ["net", "sta", "family", "channels", "locs", "lat", "lon"]
        )
        self._stations_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._stations_table.itemSelectionChanged.connect(self._on_station_selected)
        r.addWidget(self._stations_table)

        progress_row = QWidget()
        pr = QHBoxLayout(progress_row)
        pr.setContentsMargins(0, 0, 0, 0)

        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        pr.addWidget(self._progress, 1)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel)
        pr.addWidget(self._cancel_btn)

        r.addWidget(progress_row)

        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setPlaceholderText("Downloader output will appear here...")
        r.addWidget(self._log)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([420, 880])

        # Avoid extra stretch; the splitter should fill the space.

        # Seed common families.
        self._ensure_family_checkboxes({"HH", "BH", "EH", "SH"})

    def _on_all_families_toggled(self, checked: bool) -> None:
        for cb in self._family_checks.values():
            cb.setEnabled(not checked)

    def _ensure_family_checkboxes(self, families: set[str]) -> None:
        for fam in sorted(families):
            if fam in self._family_checks:
                continue
            cb = QCheckBox(fam)
            cb.setChecked(True)
            cb.setEnabled(not self._all_families.isChecked())
            self._family_checks[fam] = cb
            self._families_layout.addWidget(cb)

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
            self._events_table.setItem(r, 3, QTableWidgetItem(f"{ev.latitude:.4f}"))
            self._events_table.setItem(r, 4, QTableWidgetItem(f"{ev.longitude:.4f}"))

            raw_ok, base_ok = self._event_cache_status(ev)
            self._events_table.setItem(
                r, 5, QTableWidgetItem("yes" if raw_ok else "no")
            )
            self._events_table.setItem(
                r, 6, QTableWidgetItem("yes" if base_ok else "no")
            )
        self._events_table.resizeColumnsToContents()

    def _refresh_event_statuses(self) -> None:
        if not self._state.events:
            return
        for row in range(self._events_table.rowCount()):
            event_id_item = self._events_table.item(row, 0)
            if not event_id_item:
                continue
            ev = next(
                (e for e in self._state.events if e.event_id == event_id_item.text()),
                None,
            )
            if ev is None:
                continue
            raw_ok, base_ok = self._event_cache_status(ev)
            self._events_table.setItem(
                row, 5, QTableWidgetItem("yes" if raw_ok else "no")
            )
            self._events_table.setItem(
                row, 6, QTableWidgetItem("yes" if base_ok else "no")
            )

    def _event_cache_status(self, ev: Event) -> tuple[bool, bool]:
        """Return (raw_downloaded, base_processed) for an event."""
        if not self._state.project_dir:
            return (False, False)
        raw_dir = self._state.project_dir / "cache" / "waveforms" / "raw" / ev.event_id
        inv_dir = self._state.project_dir / "cache" / "inventories" / ev.event_id
        base_dir = (
            self._state.project_dir
            / "cache"
            / "waveforms"
            / "base_processed"
            / ev.event_id
        )

        raw_ok = (
            raw_dir.exists()
            and any(raw_dir.glob("*.mseed"))
            and inv_dir.exists()
            and any(inv_dir.glob("*.xml"))
        )
        base_ok = base_dir.exists() and any(base_dir.glob("*.mseed"))
        return (raw_ok, base_ok)

    def _on_event_selected(self) -> None:
        rows = self._events_table.selectionModel().selectedRows()
        if not rows or not self._state.events:
            self._state.selected_event = None
            self.event_changed.emit(None)
            self._discover_btn.setEnabled(False)
            return
        idx = rows[0].row()
        self._state.selected_event = self._state.events[idx]
        self.event_changed.emit(self._state.selected_event)
        self._discover_btn.setEnabled(True)

        self._maybe_emit_cached_raw(cast(Event, self._state.selected_event))

    def _maybe_emit_cached_raw(self, ev: Event) -> None:
        if not self._state.project_dir:
            return
        raw_dir = self._state.project_dir / "cache" / "waveforms" / "raw" / ev.event_id
        inv_dir = self._state.project_dir / "cache" / "inventories" / ev.event_id

        raw_files = (
            sorted(
                raw_dir.glob("*.mseed"), key=lambda p: p.stat().st_mtime, reverse=True
            )
            if raw_dir.exists()
            else []
        )
        inv_files = (
            sorted(inv_dir.glob("*.xml"), key=lambda p: p.stat().st_mtime, reverse=True)
            if inv_dir.exists()
            else []
        )
        if not raw_files or not inv_files:
            return

        self._downloaded_raw_mseed = raw_files[0]
        self._downloaded_stationxml = inv_files[0]
        self.raw_available.emit(
            {
                "raw_mseed": str(self._downloaded_raw_mseed),
                "stationxml": str(self._downloaded_stationxml),
            }
        )

    def _on_discover(self) -> None:
        ev = self._state.selected_event
        if not ev:
            return
        self._log_auth_context("discover")

        radius_km = float(self._radius_km.value())
        selected_families = {
            fam for fam, cb in self._family_checks.items() if cb.isChecked()
        }
        cfg = StationDiscoveryConfig(
            radius_km=radius_km,
            start_pad_s=float(self._pad_before.value()),
            end_pad_s=float(self._pad_after.value()),
            channel_families=None
            if self._all_families.isChecked()
            else selected_families,
        )

        self._start_task_ui(indeterminate=True)
        self._log_line(
            f"Discover (selected): {ev.public_id}  radius_km={cfg.radius_km}  families={cfg.channel_families or 'ALL'}"
        )

        def work(ctx) -> list[StationChannel]:
            ctx.report(f"Discovering stations for {ev.public_id}...")
            return discover_station_channels(
                ev,
                cfg,
                user=self._earthscope_user,
                password=self._earthscope_password,
            )

        handle = self._runner.submit(work)
        self._active_task = handle
        handle.worker.signals.progress.connect(self._on_task_progress)
        handle.worker.signals.finished.connect(self._on_discover_done)
        handle.worker.signals.failed.connect(self._on_task_failed)

    def _on_discover_done(self, payload: object) -> None:
        self._finish_task_ui()
        stations = cast(list[StationChannel], payload)
        self._state.stations = stations
        self._ensure_family_checkboxes(
            {s.channel_family for s in stations if s.channel_family}
        )
        self._populate_stations(stations)
        self.stations_changed.emit(stations)
        self._download_btn.setEnabled(
            (self._state.project_dir is not None) and (len(stations) > 0)
        )
        self._download_all_btn.setEnabled(
            self._state.events is not None and len(self._state.events) > 0
        )
        uniq = {(s.network, s.station) for s in stations}
        self._log_line(
            f"Discover complete: {len(uniq)} stations, {len(stations)} channels"
        )

    def _populate_stations(self, stations: list[StationChannel]) -> None:
        self._stations_table.setRowCount(0)
        self._station_row_key = []

        # Group: 1 row per (net, sta, channel family) rather than 1 row per component.
        grouped: dict[tuple[str, str, str], dict[str, object]] = {}
        for sc in stations:
            key = (sc.network, sc.station, sc.channel_family)
            g = grouped.get(key)
            if g is None:
                g = {
                    "network": sc.network,
                    "station": sc.station,
                    "family": sc.channel_family,
                    "channels": set(),
                    "locs": set(),
                    "lat": sc.latitude,
                    "lon": sc.longitude,
                }
                grouped[key] = g
            cast(set, g["channels"]).add(sc.channel)
            cast(set, g["locs"]).add(sc.location or "")

        for key in sorted(grouped.keys()):
            g = grouped[key]
            channels = sorted(cast(set[str], g["channels"]))
            locs = sorted(cast(set[str], g["locs"]))
            channels_str = ",".join(channels)
            locs_str = ",".join([x for x in locs if x]) or ""
            lat = cast(float, g["lat"])
            lon = cast(float, g["lon"])

            r = self._stations_table.rowCount()
            self._stations_table.insertRow(r)
            self._stations_table.setItem(
                r, 0, QTableWidgetItem(cast(str, g["network"]))
            )
            self._stations_table.setItem(
                r, 1, QTableWidgetItem(cast(str, g["station"]))
            )
            self._stations_table.setItem(r, 2, QTableWidgetItem(cast(str, g["family"])))
            self._stations_table.setItem(r, 3, QTableWidgetItem(channels_str))
            self._stations_table.setItem(r, 4, QTableWidgetItem(locs_str))
            self._stations_table.setItem(r, 5, QTableWidgetItem(f"{lat:.4f}"))
            self._stations_table.setItem(r, 6, QTableWidgetItem(f"{lon:.4f}"))
            self._station_row_key.append(key)
        self._stations_table.resizeColumnsToContents()

    def _on_station_selected(self) -> None:
        rows = self._stations_table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        net_item = self._stations_table.item(row, 0)
        sta_item = self._stations_table.item(row, 1)
        if not net_item or not sta_item:
            return
        self.station_selected.emit(net_item.text(), sta_item.text())

    def _on_download(self) -> None:
        if (
            not self._state.project_dir
            or not self._state.selected_event
            or not self._state.stations
        ):
            return
        self._log_auth_context("download")
        ev = self._state.selected_event
        stations = self._state.stations
        project_dir = self._state.project_dir
        max_stations = int(self._max_stations.value())
        cfg = WaveformDownloadConfig(
            max_stations=None if max_stations == 0 else max_stations,
            pad_before_s=float(self._pad_before.value()),
            pad_after_s=float(self._pad_after.value()),
        )

        self._start_task_ui(indeterminate=True)
        self._log_line(f"Download (selected): {ev.public_id}")

        def work(ctx) -> object:
            ctx.report(f"Downloading waveforms for {ev.public_id}...")
            data = download_event_data(
                project_dir,
                ev,
                stations,
                cfg,
                user=self._earthscope_user,
                password=self._earthscope_password,
                progress=ctx.report,
            )
            return {
                "raw_mseed": str(data.waveforms_mseed),
                "stationxml": str(data.stationxml),
            }

        handle = self._runner.submit(work)
        self._active_task = handle
        handle.worker.signals.progress.connect(self._on_task_progress)
        handle.worker.signals.finished.connect(self._on_download_done)
        handle.worker.signals.failed.connect(self._on_task_failed)

    def _on_download_done(self, payload: object) -> None:
        self._finish_task_ui()
        d = cast(dict[str, str], payload)
        self._downloaded_raw_mseed = Path(d["raw_mseed"])
        self._downloaded_stationxml = Path(d["stationxml"])
        self.raw_available.emit(d)
        self._refresh_event_statuses()
        self._log_line(f"Download complete: {self._downloaded_raw_mseed}")

        # Quick sanity: how many stations actually ended up in the file?
        try:
            from obspy import read

            st = read(str(self._downloaded_raw_mseed), headonly=True)
            pairs = {(tr.stats.network, tr.stats.station) for tr in st}
            self._log_line(f"Stations in MiniSEED: {len(pairs)}")
        except Exception:
            pass

    def _on_download_all(self) -> None:
        if not self._state.project_dir or not self._state.events:
            return
        self._log_auth_context("download-all")

        events = list(self._state.events)
        project_dir = self._state.project_dir
        reuse = self._reuse_stations.isChecked()
        stations = self._state.stations
        radius_km = float(self._radius_km.value())
        selected_families = {
            fam for fam, cb in self._family_checks.items() if cb.isChecked()
        }
        cfg_discover = StationDiscoveryConfig(
            radius_km=radius_km,
            start_pad_s=float(self._pad_before.value()),
            end_pad_s=float(self._pad_after.value()),
            channel_families=None
            if self._all_families.isChecked()
            else selected_families,
        )
        max_stations = int(self._max_stations.value())
        cfg_download = WaveformDownloadConfig(
            max_stations=None if max_stations == 0 else max_stations,
            pad_before_s=float(self._pad_before.value()),
            pad_after_s=float(self._pad_after.value()),
        )

        self._start_task_ui(indeterminate=False, maximum=len(events))
        self._log_line(
            f"Download all events: count={len(events)} reuse_stations={reuse}"
        )

        def work(ctx) -> object:
            done = 0

            stations_local = stations
            if reuse and not stations_local:
                ctx.report(
                    f"Reuse station set enabled, but none discovered yet; discovering once using {events[0].public_id}..."
                )
                stations_local = discover_station_channels(
                    events[0],
                    cfg_discover,
                    user=self._earthscope_user,
                    password=self._earthscope_password,
                )

            for ev in events:
                if ctx.cancel.is_cancelled:
                    ctx.report("cancelled")
                    break

                raw_ok, _ = self._event_cache_status(ev)
                if raw_ok:
                    ctx.report(f"Skip {ev.public_id}: already downloaded")
                    done += 1
                    ctx.report(f"progress:{done}/{len(events)}")
                    continue

                ev_stations = stations_local
                if not reuse:
                    ctx.report(f"Discovering stations for {ev.public_id}...")
                    ev_stations = discover_station_channels(
                        ev,
                        cfg_discover,
                        user=self._earthscope_user,
                        password=self._earthscope_password,
                    )

                if not ev_stations:
                    ctx.report(f"No stations for {ev.public_id}; skipping")
                    done += 1
                    ctx.report(f"progress:{done}/{len(events)}")
                    continue

                ctx.report(f"Downloading {ev.public_id}...")
                download_event_data(
                    project_dir,
                    ev,
                    ev_stations,
                    cfg_download,
                    user=self._earthscope_user,
                    password=self._earthscope_password,
                    progress=ctx.report,
                )
                ctx.report(f"Downloaded {ev.public_id}")
                done += 1
                ctx.report(f"progress:{done}/{len(events)}")

            return {"done": done, "total": len(events)}

        handle = self._runner.submit(work)
        self._active_task = handle
        handle.worker.signals.progress.connect(self._on_task_progress)
        handle.worker.signals.finished.connect(self._on_download_all_done)
        handle.worker.signals.failed.connect(self._on_task_failed)

    def _on_download_all_done(self, payload: object) -> None:
        self._finish_task_ui()
        d = cast(dict[str, int], payload)
        self._refresh_event_statuses()
        self._log_line(f"Download all complete: {d.get('done')}/{d.get('total')}")

    def _on_auth(self) -> None:
        dlg = AuthDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._earthscope_user = dlg.user
        self._earthscope_password = dlg.password
        self._earthscope_source = "dialog"
        self._refresh_auth_label()

    def _log_auth_context(self, action: str) -> None:
        user = (self._earthscope_user or "").strip()
        password = self._earthscope_password or ""
        self._log_line(
            f"Auth context ({action}): source={self._earthscope_source} user={user or '(none)'} password_len={len(password)}"
        )

    def _on_task_failed(self, msg: str) -> None:
        self._finish_task_ui()
        if msg.strip().lower() == "cancelled":
            self._log_line("Cancelled")
            self._refresh_event_statuses()
            return

        self._log_line(f"ERROR: {msg}")
        hint = ""
        if (
            ("FDSNUnauthorizedException" in msg)
            or ("digest auth failed" in msg)
            or (" 401" in msg)
        ):
            hint = (
                "\n\nAuth hint:\n"
                "- EarthScope moved dataselect to https://service.earthscope.org and requires NEW FDSNWS credentials.\n"
                "- Go to https://www.earthscope.org/user -> Credentials -> REVEAL MY CREDENTIALS -> CREATE FDSNWS CREDENTIALS.\n"
                "- The older IRIS/DS license 'user-data' keys may not work after the cloud transition.\n"
            )
        QMessageBox.critical(self, "Task failed", msg + hint)

    def _on_cancel(self) -> None:
        if self._active_task is None:
            return
        self._log_line("Cancel requested...")
        self._active_task.cancel()
        self._cancel_btn.setEnabled(False)

    def _on_task_progress(self, msg: str) -> None:
        m = re.match(r"^progress:(\d+)/(\d+)$", msg.strip())
        if m:
            cur = int(m.group(1))
            total = int(m.group(2))
            if total > 0:
                self._progress.setRange(0, total)
                self._progress.setValue(cur)
            return
        self._log_line(msg)

    def _log_line(self, msg: str) -> None:
        self._log.appendPlainText(msg)

    def _start_task_ui(self, indeterminate: bool, maximum: int = 1) -> None:
        # Disable actions while a background task is running.
        self._discover_btn.setEnabled(False)
        self._download_btn.setEnabled(False)
        self._download_all_btn.setEnabled(False)
        self._cancel_btn.setEnabled(True)

        if indeterminate:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, maximum)
            self._progress.setValue(0)

    def _finish_task_ui(self) -> None:
        # Restore enabled state.
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._cancel_btn.setEnabled(False)
        self._active_task = None

        if self._state.selected_event is not None:
            self._discover_btn.setEnabled(True)

        self._download_btn.setEnabled(
            (self._state.project_dir is not None)
            and (self._state.stations is not None)
            and (len(self._state.stations) > 0)
        )
        self._download_all_btn.setEnabled(
            self._state.events is not None and len(self._state.events) > 0
        )
