from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import cast

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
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
    QSplitter,
)

from focmech_gui.domain.event import Event
from focmech_gui.infra.task_runner import TaskRunner
from focmech_gui.services.preprocess import BaseProcessConfig, base_process_mseed


@dataclass
class PreprocessContext:
    project_dir: Path | None = None
    events: list[Event] | None = None
    event: Event | None = None
    raw_mseed: Path | None = None
    stationxml: Path | None = None


class PreprocessTab(QWidget):
    base_processed = Signal(object)  # Path
    event_requested = Signal(str)  # event_id

    def __init__(self, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._ctx = PreprocessContext()
        self._active_task = None
        self._suppress_event_request = False

        layout = QVBoxLayout(self)

        header = QWidget()
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("Preprocessing"))
        h.addStretch(1)
        layout.addWidget(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        splitter.setOpaqueResize(True)
        layout.addWidget(splitter, 1)

        # Left: event status
        left = QWidget()
        l = QVBoxLayout(left)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(QLabel("Events"))
        self._events_table = QTableWidget(0, 5)
        self._events_table.setHorizontalHeaderLabels(
            ["event_id", "publicId", "time", "raw", "base"]
        )
        self._events_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._events_table.itemSelectionChanged.connect(self._on_event_selected)
        l.addWidget(self._events_table)
        splitter.addWidget(left)

        # Right: settings + actions
        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(0, 0, 0, 0)

        inputs = QWidget()
        i = QVBoxLayout(inputs)
        i.setContentsMargins(0, 0, 0, 0)

        self._raw_label = QLabel("Raw: (none)")
        self._stationxml_label = QLabel("StationXML: (none)")
        self._base_label = QLabel("Base processed: (none)")
        i.addWidget(self._raw_label)
        i.addWidget(self._stationxml_label)
        i.addWidget(self._base_label)
        r.addWidget(inputs)

        cfg_row = QWidget()
        cfg = QHBoxLayout(cfg_row)
        cfg.setContentsMargins(0, 0, 0, 0)

        cfg.addWidget(QLabel("Output:"))
        self._output = QComboBox()
        self._output.addItems(["VEL", "DISP", "ACC"])
        cfg.addWidget(self._output)

        cfg.addWidget(QLabel("Water level:"))
        self._water_level = QDoubleSpinBox()
        self._water_level.setRange(0.0, 1000.0)
        self._water_level.setDecimals(1)
        self._water_level.setValue(60.0)
        cfg.addWidget(self._water_level)

        self._do_detrend = QCheckBox("Detrend")
        self._do_detrend.setChecked(True)
        cfg.addWidget(self._do_detrend)

        self._do_taper = QCheckBox("Taper")
        self._do_taper.setChecked(True)
        cfg.addWidget(self._do_taper)

        cfg.addWidget(QLabel("Pre-filt:"))
        self._pf1 = QDoubleSpinBox()
        self._pf1.setRange(0.001, 200.0)
        self._pf1.setDecimals(3)
        self._pf1.setValue(0.05)
        self._pf2 = QDoubleSpinBox()
        self._pf2.setRange(0.001, 200.0)
        self._pf2.setDecimals(3)
        self._pf2.setValue(0.10)
        self._pf3 = QDoubleSpinBox()
        self._pf3.setRange(0.001, 200.0)
        self._pf3.setDecimals(3)
        self._pf3.setValue(20.0)
        self._pf4 = QDoubleSpinBox()
        self._pf4.setRange(0.001, 200.0)
        self._pf4.setDecimals(3)
        self._pf4.setValue(25.0)
        cfg.addWidget(self._pf1)
        cfg.addWidget(self._pf2)
        cfg.addWidget(self._pf3)
        cfg.addWidget(self._pf4)

        # Parallel workers selector
        cfg.addWidget(QLabel("Workers:"))
        self._max_cpu_cores = os.cpu_count() or 1
        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(0, self._max_cpu_cores)
        self._workers_spin.setValue(0)  # 0 = use all available cores
        self._workers_spin.setSpecialValueText("Auto")  # Display "Auto" when value is 0
        self._workers_spin.setToolTip(
            f"Number of parallel workers for response removal.\n"
            f"0 = Auto (use all {self._max_cpu_cores} cores)\n"
            f"1 = Sequential processing\n"
            f"2-{self._max_cpu_cores} = Parallel processing with N workers"
        )
        cfg.addWidget(self._workers_spin)

        cfg.addStretch(1)
        r.addWidget(cfg_row)

        actions = QWidget()
        a = QHBoxLayout(actions)
        a.setContentsMargins(0, 0, 0, 0)

        self._run_selected = QPushButton("Run (Selected)")
        self._run_selected.setEnabled(False)
        self._run_selected.clicked.connect(self._on_run_selected)
        a.addWidget(self._run_selected)

        self._run_all = QPushButton("Run All (Downloaded)")
        self._run_all.setEnabled(False)
        self._run_all.clicked.connect(self._on_run_all)
        a.addWidget(self._run_all)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel)
        a.addWidget(self._cancel_btn)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self._refresh_event_statuses)
        a.addWidget(self._refresh_btn)

        a.addStretch(1)
        r.addWidget(actions)

        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        r.addWidget(self._progress)

        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setPlaceholderText("Preprocessing output will appear here...")
        r.addWidget(self._log, 1)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([420, 880])

        # Avoid extra stretch; the splitter should fill the space.

    def set_context(
        self,
        project_dir: Path,
        events: list[Event],
        event: Event | None,
        raw_mseed: Path | None,
        stationxml: Path | None,
    ) -> None:
        self._ctx.project_dir = project_dir
        self._ctx.events = events
        self._ctx.event = event
        self._ctx.raw_mseed = raw_mseed
        self._ctx.stationxml = stationxml

        if self._events_table.rowCount() != len(events):
            self._populate_events(events)
        else:
            self._refresh_event_statuses()

        self._raw_label.setText(f"Raw: {raw_mseed}" if raw_mseed else "Raw: (none)")
        self._stationxml_label.setText(
            f"StationXML: {stationxml}" if stationxml else "StationXML: (none)"
        )
        self._base_label.setText("Base processed: (none)")

        self._run_selected.setEnabled(bool(event and raw_mseed and stationxml))
        self._run_all.setEnabled(len(events) > 0)

        if event is not None:
            self._select_event_row(event.event_id)

    def _cfg(self) -> BaseProcessConfig:
        workers = int(self._workers_spin.value())
        return BaseProcessConfig(
            output=self._output.currentText(),
            water_level=float(self._water_level.value()),
            pre_filt=(
                float(self._pf1.value()),
                float(self._pf2.value()),
                float(self._pf3.value()),
                float(self._pf4.value()),
            ),
            detrend=bool(self._do_detrend.isChecked()),
            taper=bool(self._do_taper.isChecked()),
            parallel=(workers != 1),  # Disable parallel if workers == 1
            max_workers=workers if workers > 0 else None,  # 0 means None (auto)
        )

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
            raw_ok, base_ok = self._event_cache_status(ev)
            self._events_table.setItem(
                r, 3, QTableWidgetItem("yes" if raw_ok else "no")
            )
            self._events_table.setItem(
                r, 4, QTableWidgetItem("yes" if base_ok else "no")
            )
        self._events_table.resizeColumnsToContents()

    def _select_event_row(self, event_id: str) -> None:
        self._suppress_event_request = True
        self._events_table.blockSignals(True)
        try:
            for row in range(self._events_table.rowCount()):
                item = self._events_table.item(row, 0)
                if item and item.text() == event_id:
                    self._events_table.selectRow(row)
                    self._events_table.setCurrentCell(row, 0)
                    return
        finally:
            self._events_table.blockSignals(False)
            self._suppress_event_request = False

    def _event_cache_status(self, ev: Event) -> tuple[bool, bool]:
        if not self._ctx.project_dir:
            return (False, False)
        raw_dir = self._ctx.project_dir / "cache" / "waveforms" / "raw" / ev.event_id
        inv_dir = self._ctx.project_dir / "cache" / "inventories" / ev.event_id
        base_dir = (
            self._ctx.project_dir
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

    def _refresh_event_statuses(self) -> None:
        if not self._ctx.events:
            return
        for row in range(self._events_table.rowCount()):
            event_id_item = self._events_table.item(row, 0)
            if not event_id_item:
                continue
            ev = next(
                (e for e in self._ctx.events if e.event_id == event_id_item.text()),
                None,
            )
            if ev is None:
                continue
            raw_ok, base_ok = self._event_cache_status(ev)
            self._events_table.setItem(
                row, 3, QTableWidgetItem("yes" if raw_ok else "no")
            )
            self._events_table.setItem(
                row, 4, QTableWidgetItem("yes" if base_ok else "no")
            )

    def _on_event_selected(self) -> None:
        rows = self._events_table.selectionModel().selectedRows()
        if rows:
            event_id_item = self._events_table.item(rows[0].row(), 0)
            if event_id_item and not self._suppress_event_request:
                self.event_requested.emit(event_id_item.text())

        # Update the run button enablement based on current app context.
        self._run_selected.setEnabled(
            bool(self._ctx.event and self._ctx.raw_mseed and self._ctx.stationxml)
        )

    def _start_task_ui(self, indeterminate: bool, maximum: int = 1) -> None:
        self._run_selected.setEnabled(False)
        self._run_all.setEnabled(False)
        self._cancel_btn.setEnabled(True)
        if indeterminate:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, maximum)
            self._progress.setValue(0)

    def _finish_task_ui(self) -> None:
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._cancel_btn.setEnabled(False)
        self._active_task = None
        self._run_selected.setEnabled(
            bool(self._ctx.event and self._ctx.raw_mseed and self._ctx.stationxml)
        )
        self._run_all.setEnabled(bool(self._ctx.events and len(self._ctx.events) > 0))

    def _on_cancel(self) -> None:
        if self._active_task is None:
            return
        self._log.appendPlainText("Cancel requested...")
        self._active_task.cancel()
        self._cancel_btn.setEnabled(False)

    def _on_progress(self, msg: str) -> None:
        m = re.match(r"^progress:(\d+)/(\d+)$", msg.strip())
        if m:
            cur = int(m.group(1))
            total = int(m.group(2))
            self._progress.setRange(0, max(total, 1))
            self._progress.setValue(cur)
            return
        self._log.appendPlainText(msg)

    def _on_run_selected(self) -> None:
        if not (
            self._ctx.project_dir
            and self._ctx.event
            and self._ctx.raw_mseed
            and self._ctx.stationxml
        ):
            return

        project_dir = self._ctx.project_dir
        ev = self._ctx.event
        raw = self._ctx.raw_mseed
        stationxml = self._ctx.stationxml
        cfg = self._cfg()

        base_dir = project_dir / "cache" / "waveforms" / "base_processed" / ev.event_id
        out_path = base_dir / f"{raw.stem}_base.mseed"

        self._start_task_ui(indeterminate=True)
        self._log.appendPlainText(f"Run (selected): {ev.public_id} -> {out_path.name}")

        def work(ctx) -> Path | None:
            out = base_process_mseed(
                raw,
                stationxml,
                out_path,
                cfg,
                progress=ctx.report,
                is_cancelled=lambda: ctx.cancel.is_cancelled,
            )
            if out is not None:
                # Sidecar for downstream unit inference (picking amplitudes).
                try:
                    Path(str(out)).with_suffix(".units.txt").write_text(cfg.output)
                except Exception:
                    pass
            return out

        handle = self._runner.submit(work)
        self._active_task = handle
        handle.worker.signals.progress.connect(self._on_progress)
        handle.worker.signals.finished.connect(self._on_selected_done)
        handle.worker.signals.failed.connect(self._on_failed)

    def _on_selected_done(self, payload: object) -> None:
        self._finish_task_ui()
        if payload is None:
            self._log.appendPlainText("Cancelled")
            return

        base_path = Path(str(payload))
        self._base_label.setText(f"Base processed: {base_path}")
        self.base_processed.emit(base_path)
        self._refresh_event_statuses()

        try:
            from obspy import read

            st = read(str(base_path), headonly=True)
            pairs = {(tr.stats.network, tr.stats.station) for tr in st}
            self._log.appendPlainText(f"Stations in base MiniSEED: {len(pairs)}")
        except Exception:
            pass

    def _on_run_all(self) -> None:
        if not self._ctx.project_dir or not self._ctx.events:
            return

        project_dir = self._ctx.project_dir
        events = list(self._ctx.events)
        cfg = self._cfg()

        self._start_task_ui(indeterminate=False, maximum=len(events))
        self._log.appendPlainText(f"Run all: count={len(events)}")

        def work(ctx) -> dict[str, int]:
            done = 0
            skipped = 0
            cancelled = 0
            for ev in events:
                if ctx.cancel.is_cancelled:
                    cancelled = 1
                    ctx.report("cancelled")
                    break

                raw_ok, base_ok = self._event_cache_status(ev)
                if not raw_ok:
                    skipped += 1
                    done += 1
                    ctx.report(f"Skip {ev.public_id}: no raw")
                    ctx.report(f"progress:{done}/{len(events)}")
                    continue
                if base_ok:
                    skipped += 1
                    done += 1
                    ctx.report(f"Skip {ev.public_id}: already base processed")
                    ctx.report(f"progress:{done}/{len(events)}")
                    continue

                raw_dir = project_dir / "cache" / "waveforms" / "raw" / ev.event_id
                inv_dir = project_dir / "cache" / "inventories" / ev.event_id
                raw_files = sorted(
                    raw_dir.glob("*.mseed"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                inv_files = sorted(
                    inv_dir.glob("*.xml"), key=lambda p: p.stat().st_mtime, reverse=True
                )
                if not raw_files or not inv_files:
                    skipped += 1
                    done += 1
                    ctx.report(f"Skip {ev.public_id}: missing raw/inventory files")
                    ctx.report(f"progress:{done}/{len(events)}")
                    continue

                raw = raw_files[0]
                inv = inv_files[0]
                base_dir = (
                    project_dir / "cache" / "waveforms" / "base_processed" / ev.event_id
                )
                out_path = base_dir / f"{raw.stem}_base.mseed"
                ctx.report(f"Process {ev.public_id}...")
                out = base_process_mseed(
                    raw,
                    inv,
                    out_path,
                    cfg,
                    progress=ctx.report,
                    is_cancelled=lambda: ctx.cancel.is_cancelled,
                )
                if out is None:
                    cancelled = 1
                    ctx.report("cancelled")
                    break
                try:
                    from obspy import read

                    st = read(str(out), headonly=True)
                    pairs = {(tr.stats.network, tr.stats.station) for tr in st}
                    ctx.report(f"Stations in base MiniSEED: {len(pairs)}")
                except Exception:
                    pass
                try:
                    Path(str(out)).with_suffix(".units.txt").write_text(cfg.output)
                except Exception:
                    pass
                done += 1
                ctx.report(f"progress:{done}/{len(events)}")

            return {
                "done": done,
                "total": len(events),
                "skipped": skipped,
                "cancelled": cancelled,
            }

        handle = self._runner.submit(work)
        self._active_task = handle
        handle.worker.signals.progress.connect(self._on_progress)
        handle.worker.signals.finished.connect(self._on_all_done)
        handle.worker.signals.failed.connect(self._on_failed)

    def _on_all_done(self, payload: object) -> None:
        self._finish_task_ui()
        d = cast(dict[str, int], payload)
        if int(d.get("cancelled") or 0) == 1:
            self._log.appendPlainText("Cancelled")
            return
        self._refresh_event_statuses()
        self._log.appendPlainText(
            f"Run all complete: {d.get('done')}/{d.get('total')} (skipped={d.get('skipped')})"
        )

    def _on_failed(self, msg: str) -> None:
        self._finish_task_ui()
        if msg.strip().lower() == "cancelled":
            self._log.appendPlainText("Cancelled")
            return
        self._log.appendPlainText(f"ERROR: {msg}")
        QMessageBox.critical(self, "Preprocess failed", msg)
