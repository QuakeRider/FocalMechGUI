"""Full-featured SKHASH tab with velocity models, parameters, and results."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
from typing import cast

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.infra.task_runner import TaskRunner
from focmech_gui.services.picks_store import load_picks_df
from focmech_gui.services.project_settings import (
    ProjectSettings,
    SkhashParams,
    save_project_settings,
)
from focmech_gui.services.skhash import export_skhash_run_dir, run_skhash
from focmech_gui.services.station_status_store import load_station_status_df
from focmech_gui.services.tt_models import builtin_vmodel_path
from focmech_gui.ui.widgets import (
    DataSummaryWidget,
    SkhashParamsPanel,
    SkhashResultsWidget,
    VelocityModelPlot,
    BeachballWidget,
)


@dataclass(frozen=True)
class SkhashInputs:
    event: Event
    stations_df: pd.DataFrame
    picks_df: pd.DataFrame
    amp_df: pd.DataFrame | None


class SkhashTab(QWidget):
    """SKHASH tab with velocity model selection, parameter control, and results."""

    _MIN_P_POLARITIES = 6

    def __init__(self, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._project_dir: Path | None = None
        self._settings: ProjectSettings | None = None
        self._event: Event | None = None
        self._stations: list[StationChannel] | None = None
        self._events: list[Event] = []
        self._event_results: dict[str, Path] = {}  # event_id -> run_dir mapping
        self._run_in_progress = False

        self._setup_ui()

    def _setup_ui(self) -> None:
        """Set up the user interface."""
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)

        # Top section: Events Table (left) + SKHASH Parameters (right)
        top_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Events Table
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("<b>Events</b>"))

        self._events_table = QTableWidget()
        self._events_table.setColumnCount(5)
        self._events_table.setHorizontalHeaderLabels(
            ["Event ID", "Origin Time", "Location", "Depth", "Has Focal Mech"]
        )
        self._events_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self._events_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._events_table.itemSelectionChanged.connect(
            self._on_table_selection_changed
        )
        left_layout.addWidget(self._events_table)

        # Event info label
        self._event_info_label = QLabel("No event selected")
        self._event_info_label.setStyleSheet("color: gray;")
        left_layout.addWidget(self._event_info_label)

        top_splitter.addWidget(left_panel)

        # Right: SKHASH Parameters (with velocity model and controls inside)
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)

        params_container = QWidget()
        params_layout = QVBoxLayout(params_container)
        params_layout.setSpacing(12)

        # Velocity Model selector (inside parameters area)
        vmodel_group = QWidget()
        vmodel_layout = QHBoxLayout(vmodel_group)
        vmodel_layout.setContentsMargins(0, 0, 0, 0)

        vmodel_layout.addWidget(QLabel("<b>Velocity Model:</b>"))
        self._vmodel_combo = QComboBox()
        self._vmodel_combo.addItems(["Izabal", "ak135", "iasp91", "Custom CSV..."])
        self._vmodel_combo.currentTextChanged.connect(self._on_vmodel_changed)
        vmodel_layout.addWidget(self._vmodel_combo, 1)

        self._view_vmodel_btn = QPushButton("View Velocity Model")
        self._view_vmodel_btn.clicked.connect(self._on_view_vmodel)
        vmodel_layout.addWidget(self._view_vmodel_btn)

        params_layout.addWidget(vmodel_group)

        # Parameters panel
        self._params_panel = SkhashParamsPanel()
        self._params_panel.params_changed.connect(self._on_params_changed)
        params_layout.addWidget(self._params_panel)

        # Control buttons at bottom of parameters
        controls_widget = QWidget()
        controls_layout = QVBoxLayout(controls_widget)
        controls_layout.setContentsMargins(0, 8, 0, 0)
        controls_layout.setSpacing(8)

        # Reset to Defaults button
        self._reset_btn = QPushButton("Reset to Defaults")
        self._reset_btn.clicked.connect(self._on_reset_defaults)
        controls_layout.addWidget(self._reset_btn)

        controls_layout.addSpacing(12)

        # Run SKHASH button
        self._run_btn = QPushButton("Run SKHASH")
        self._run_btn.setEnabled(False)
        self._run_btn.setMinimumHeight(40)
        self._run_btn.setStyleSheet("font-weight: bold;")
        self._run_btn.clicked.connect(self._on_run)
        controls_layout.addWidget(self._run_btn)

        # Run SKHASH for all qualifying events
        self._run_all_btn = QPushButton("Run SKHASH for All Qualifying Events")
        self._run_all_btn.setEnabled(False)
        self._run_all_btn.setMinimumHeight(36)
        self._run_all_btn.clicked.connect(self._on_run_all)
        controls_layout.addWidget(self._run_all_btn)

        self._skip_existing_chk = QCheckBox(
            "Skip events with existing focal mechanisms"
        )
        self._skip_existing_chk.setChecked(True)
        controls_layout.addWidget(self._skip_existing_chk)

        self._polarity_only_chk = QCheckBox("Polarity only (no amplitude ratios)")
        self._polarity_only_chk.setChecked(False)
        self._polarity_only_chk.setToolTip(
            "Use P-polarity data only. Skip S/P amplitude ratio computation."
        )
        self._polarity_only_chk.toggled.connect(self._on_polarity_only_toggled)
        controls_layout.addWidget(self._polarity_only_chk)

        # Status label
        self._status_label = QLabel("Select an event to begin")
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        controls_layout.addWidget(self._status_label)

        controls_layout.addSpacing(12)

        # Export PDF button
        self._export_btn = QPushButton("Export PDF")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_pdf)
        controls_layout.addWidget(self._export_btn)

        # Open Results Folder button
        self._open_folder_btn = QPushButton("Open Results Folder")
        self._open_folder_btn.setEnabled(False)
        self._open_folder_btn.clicked.connect(self._on_open_folder)
        controls_layout.addWidget(self._open_folder_btn)

        params_layout.addWidget(controls_widget)
        params_layout.addStretch()

        right_scroll.setWidget(params_container)
        top_splitter.addWidget(right_scroll)

        top_splitter.setSizes([400, 400])
        main_layout.addWidget(top_splitter, 2)

        # Middle section: Data Summary, Focal Mech Info, Focal Mech Plot (horizontal)
        middle_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Input Data Summary
        self._data_summary = DataSummaryWidget()
        middle_splitter.addWidget(self._data_summary)

        # Middle: Focal Mechanism Info
        middle_panel = QWidget()
        middle_layout = QVBoxLayout(middle_panel)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.addWidget(QLabel("<b>Focal Mechanism</b>"))

        self._strike_label = QLabel("Strike: --")
        self._dip_label = QLabel("Dip: --")
        self._rake_label = QLabel("Rake: --")
        self._quality_label = QLabel("Quality: --")
        self._n_acceptable_label = QLabel("Acceptable: --")
        self._rms_label = QLabel("RMS: --")

        middle_layout.addWidget(self._strike_label)
        middle_layout.addWidget(self._dip_label)
        middle_layout.addWidget(self._rake_label)
        middle_layout.addWidget(self._quality_label)
        middle_layout.addWidget(self._n_acceptable_label)
        middle_layout.addWidget(self._rms_label)
        middle_layout.addStretch()

        middle_splitter.addWidget(middle_panel)

        # Right: Focal Mechanism Plot (Beachball)
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("<b>Focal Mechanism Plot</b>"))

        self._beachball = BeachballWidget()
        right_layout.addWidget(self._beachball, 1)

        middle_splitter.addWidget(right_panel)

        middle_splitter.setSizes([300, 200, 300])
        main_layout.addWidget(middle_splitter, 1)

        # Log at the bottom
        log_widget = QWidget()
        log_layout = QVBoxLayout(log_widget)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.addWidget(QLabel("<b>Log:</b>"))
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumHeight(120)
        self._log.setMinimumHeight(80)
        log_layout.addWidget(self._log)

        main_layout.addWidget(log_widget)

        # Velocity model plot (hidden, used for dialog)
        self._vmodel_plot = VelocityModelPlot()
        self._vmodel_plot.setMinimumHeight(200)

        # Results widget (hidden, used for loading results)
        self._results = SkhashResultsWidget()
        self._results.hide()

        # Event combo (hidden, kept for compatibility)
        self._event_combo = QComboBox()
        self._event_combo.hide()

    def set_context(
        self,
        project_dir: Path,
        settings: ProjectSettings,
        event: Event | None,
        stations: list[StationChannel] | None,
        events: list[Event] | None = None,
    ) -> None:
        """Set the current context (called by MainWindow)."""
        prev_project_dir = self._project_dir
        self._project_dir = project_dir
        self._settings = settings
        self._event = event
        self._stations = stations

        # Update events list if provided
        if events is not None:
            self._events = events
            if prev_project_dir != project_dir:
                self._event_results = {}
            self._scan_existing_results()
            self._populate_events_table()

        # Update UI from settings
        self._params_panel.set_params(settings.skhash_params)

        # Update velocity model selector
        vmodel_sel = settings.skhash_params.vmodel_selection
        index = self._vmodel_combo.findText(vmodel_sel)
        if index >= 0:
            self._vmodel_combo.setCurrentIndex(index)

        # Load velocity model (internally, not displayed)
        self._load_vmodel()

        # Update data summary
        self._update_data_summary()

        # Update run button state
        self._refresh_enabled()

        if self._event and self._event.event_id in self._event_results:
            self._load_event_results(self._event.event_id)
        elif self._event:
            self._clear_results_display()

    def _load_vmodel(self) -> None:
        """Load and display the current velocity model."""
        if not self._settings:
            return

        selection = self._settings.skhash_params.vmodel_selection

        try:
            if selection in ("Izabal", "ak135", "iasp91"):
                path = builtin_vmodel_path(selection)
                self._vmodel_plot.load_tvel(path)
            elif selection == "Custom":
                csv_path = self._settings.skhash_params.custom_vmodel_csv
                if csv_path:
                    from focmech_gui.services.tt_models import csv_to_tvel
                    import tempfile

                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".tvel", delete=False
                    ) as f:
                        tvel_path = Path(f.name)
                    csv_to_tvel(Path(csv_path), tvel_path)
                    self._vmodel_plot.load_tvel(tvel_path)
                    tvel_path.unlink()
                else:
                    self._vmodel_plot.clear()
            else:
                self._vmodel_plot.clear()
        except Exception as e:
            self._log.append(f"Error loading velocity model: {e}")
            self._vmodel_plot.clear()

    def _populate_events_table(self) -> None:
        """Populate the events table."""
        self._events_table.setRowCount(0)

        if not self._events:
            return

        self._events_table.setRowCount(len(self._events))

        for i, event in enumerate(self._events):
            # Event ID
            item = QTableWidgetItem(str(event.event_id))
            item.setData(Qt.ItemDataRole.UserRole, event.event_id)
            self._events_table.setItem(i, 0, item)

            # Origin Time
            self._events_table.setItem(
                i,
                1,
                QTableWidgetItem(event.origin_time_utc.strftime("%Y-%m-%d %H:%M:%S")),
            )

            # Location
            loc_text = f"{event.latitude:.2f}, {event.longitude:.2f}"
            self._events_table.setItem(i, 2, QTableWidgetItem(loc_text))

            # Depth
            self._events_table.setItem(
                i, 3, QTableWidgetItem(f"{event.depth_km:.1f} km")
            )

            # Has Focal Mechanism
            has_mech = event.event_id in self._event_results
            mech_text = "Yes" if has_mech else "No"
            mech_item = QTableWidgetItem(mech_text)
            if has_mech:
                mech_item.setBackground(Qt.GlobalColor.green)
                mech_item.setForeground(Qt.GlobalColor.white)
            self._events_table.setItem(i, 4, mech_item)

        self._events_table.resizeColumnsToContents()

    def _on_table_selection_changed(self) -> None:
        """Handle selection change in events table."""
        selected_items = self._events_table.selectedItems()
        if not selected_items:
            return

        # Get the event_id from the first column of the selected row
        row = selected_items[0].row()
        event_id = self._events_table.item(row, 0).data(Qt.ItemDataRole.UserRole)

        # Find the event in our list
        for event in self._events:
            if event.event_id == event_id:
                self._event = event
                self._update_event_info_label()
                self._update_data_summary()
                self._refresh_enabled()

                # Check if we have results for this event
                if event_id in self._event_results:
                    self._load_event_results(event_id)
                else:
                    self._clear_results_display()
                break

    def _update_event_info_label(self) -> None:
        """Update the event info label with current event details."""
        if not self._event:
            self._event_info_label.setText("No event selected")
            self._event_info_label.setStyleSheet("color: gray;")
            return

        info = (
            f"Depth: {self._event.depth_km:.1f}km | "
            f"Loc: {self._event.latitude:.2f}, {self._event.longitude:.2f} | "
            f"Time: {self._event.origin_time_utc.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        self._event_info_label.setText(info)
        self._event_info_label.setStyleSheet("color: black;")

    def _load_event_results(self, event_id: str) -> None:
        """Load and display results for a specific event."""
        if event_id not in self._event_results:
            return

        run_dir = self._event_results[event_id]
        self._load_results_from_dir(run_dir)

    def _load_results_from_dir(self, run_dir: Path) -> bool:
        """Load results from a directory and update the display."""
        preferred_path = run_dir / "mech_preferred.csv"
        acceptable_path = run_dir / "mech_acceptable.csv"

        if not preferred_path.exists():
            return False

        try:
            df = pd.read_csv(preferred_path)
            if df.empty:
                return False

            # Get first (preferred) mechanism
            row = df.iloc[0]

            strike = float(row.get("strike", 0))
            dip = float(row.get("dip", 0))
            rake = float(row.get("rake", 0))
            quality = str(row.get("quality", "?"))
            rms = float(row.get("misfit_rms", 0)) if "misfit_rms" in row else None

            # Count acceptable mechanisms
            n_acceptable = 0
            if acceptable_path.exists():
                try:
                    acc_df = pd.read_csv(acceptable_path)
                    n_acceptable = len(acc_df)
                except Exception:
                    pass

            # Update beachball
            self._beachball.set_mechanism(
                strike=strike,
                dip=dip,
                rake=rake,
                quality=quality,
                n_acceptable=n_acceptable,
                rms=rms,
            )

            # Update labels
            self._strike_label.setText(f"Strike: {strike:.1f}°")
            self._dip_label.setText(f"Dip: {dip:.1f}°")
            self._rake_label.setText(f"Rake: {rake:.1f}°")
            self._quality_label.setText(f"Quality: {quality}")
            self._n_acceptable_label.setText(f"Acceptable: {n_acceptable}")
            if rms is not None:
                self._rms_label.setText(f"RMS: {rms:.3f}")
            else:
                self._rms_label.setText("RMS: --")

            # Enable export buttons
            self._export_btn.setEnabled(True)
            self._open_folder_btn.setEnabled(True)

            # Store run_dir for export/folder operations
            self._results._run_dir = run_dir

            return True

        except Exception:
            return False

    def _clear_results_display(self) -> None:
        """Clear the results display."""
        self._beachball.clear()
        self._strike_label.setText("Strike: --")
        self._dip_label.setText("Dip: --")
        self._rake_label.setText("Rake: --")
        self._quality_label.setText("Quality: --")
        self._n_acceptable_label.setText("Acceptable: --")
        self._rms_label.setText("RMS: --")
        self._export_btn.setEnabled(False)
        self._open_folder_btn.setEnabled(False)

    def _has_preferred_solution(self, preferred_path: Path) -> bool:
        try:
            df = pd.read_csv(preferred_path, nrows=1)
        except Exception:
            return False
        return not df.empty

    def _map_csv_path(self) -> Path | None:
        if not self._project_dir:
            return None
        return self._project_dir / "skhash_mechanisms_map.csv"

    def _write_map_csv(self) -> None:
        out_path = self._map_csv_path()
        if out_path is None:
            return

        columns = [
            "event_id",
            "public_id",
            "origin_time",
            "origin_lat",
            "origin_lon",
            "origin_depth_km",
            "strike",
            "dip",
            "rake",
            "quality",
            "misfit_rms",
            "run_dir",
        ]
        rows: list[dict[str, object]] = []

        def pick_value(row: pd.Series, key: str, fallback: object) -> object:
            value = row.get(key)
            if value is None or pd.isna(value):
                return fallback
            return value

        for event in self._events:
            run_dir = self._event_results.get(event.event_id)
            if not run_dir:
                continue
            preferred_path = run_dir / "mech_preferred.csv"
            if not preferred_path.exists():
                continue
            try:
                df = pd.read_csv(preferred_path, nrows=1)
            except Exception:
                continue
            if df.empty:
                continue
            row = df.iloc[0]

            rows.append(
                {
                    "event_id": event.event_id,
                    "public_id": event.public_id,
                    "origin_time": pick_value(
                        row, "time", event.origin_time_utc.isoformat()
                    ),
                    "origin_lat": pick_value(row, "origin_lat", event.latitude),
                    "origin_lon": pick_value(row, "origin_lon", event.longitude),
                    "origin_depth_km": pick_value(
                        row, "origin_depth_km", event.depth_km
                    ),
                    "strike": pick_value(row, "strike", ""),
                    "dip": pick_value(row, "dip", ""),
                    "rake": pick_value(row, "rake", ""),
                    "quality": pick_value(row, "quality", ""),
                    "misfit_rms": pick_value(row, "misfit_rms", ""),
                    "run_dir": str(run_dir),
                }
            )

        out_df = pd.DataFrame(rows, columns=columns)
        out_df.to_csv(out_path, index=False)

    def _scan_existing_results(self) -> None:
        if not self._project_dir or not self._events:
            self._event_results = {}
            self._write_map_csv()
            return

        runs_root = self._project_dir / "skhash_runs"
        if not runs_root.exists():
            self._event_results = {}
            self._write_map_csv()
            return

        results: dict[str, Path] = {}
        for event in self._events:
            event_dir = runs_root / event.event_id
            if not event_dir.exists():
                continue

            run_dirs = sorted(
                [p for p in event_dir.iterdir() if p.is_dir()],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )

            for run_dir in run_dirs:
                preferred_path = run_dir / "mech_preferred.csv"
                if not preferred_path.exists():
                    continue
                if self._has_preferred_solution(preferred_path):
                    results[event.event_id] = run_dir
                    break

        self._event_results = results
        self._write_map_csv()

    def _on_event_selected(self, index: int) -> None:
        """Handle event selection from combo box."""
        if index <= 0 or not self._events:  # "Select..." item or no events
            return

        # Get selected event_id from combo data
        event_id = self._event_combo.itemData(index)
        if not event_id:
            return

        # Find the event in our list
        for event in self._events:
            if event.event_id == event_id:
                self._event = event
                self._update_event_info_label()
                self._update_data_summary()
                self._refresh_enabled()

                # Update the table selection
                self._update_table_selection(event_id)

                # Check if we have results for this event
                if event_id in self._event_results:
                    self._load_event_results(event_id)
                else:
                    self._clear_results_display()
                break

    def _on_vmodel_changed(self, text: str) -> None:
        """Handle velocity model selection change."""
        if not self._settings:
            return

        if text == "Custom CSV...":
            # Open file dialog
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                "Select Velocity Model CSV",
                "",
                "CSV Files (*.csv);;All Files (*)",
            )
            if file_path:
                self._settings.skhash_params.vmodel_selection = "Custom"
                self._settings.skhash_params.custom_vmodel_csv = file_path
                self._save_settings()
                self._load_vmodel()
            else:
                # Revert to previous selection
                prev = self._settings.skhash_params.vmodel_selection
                idx = self._vmodel_combo.findText(prev)
                if idx >= 0:
                    self._vmodel_combo.setCurrentIndex(idx)
        else:
            self._settings.skhash_params.vmodel_selection = text
            self._save_settings()
            self._load_vmodel()

    def _on_view_vmodel(self) -> None:
        """Show velocity model viewer in a dialog."""
        from PySide6.QtWidgets import QDialog, QVBoxLayout

        dialog = QDialog(self)
        dialog.setWindowTitle("Velocity Model Viewer")
        dialog.setMinimumSize(600, 400)

        layout = QVBoxLayout(dialog)

        # Update plot with current event depth
        if self._event:
            self._vmodel_plot.set_event_depth(float(self._event.depth_km))
        else:
            self._vmodel_plot.set_event_depth(None)

        layout.addWidget(self._vmodel_plot)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)

        dialog.exec()

    def _on_params_changed(self) -> None:
        """Handle parameter changes."""
        if self._settings:
            self._settings.skhash_params = self._params_panel.get_params()
            self._save_settings()
            self._update_data_summary()

    def _on_polarity_only_toggled(self, checked: bool) -> None:
        """Handle polarity-only toggle state change."""
        self._params_panel.set_polarity_only(checked)
        self._data_summary.set_polarity_only(checked)
        self._update_data_summary()

    def _on_reset_defaults(self) -> None:
        """Reset all parameters to defaults with confirmation."""
        reply = QMessageBox.question(
            self,
            "Reset to Defaults",
            "Are you sure you want to reset all parameters to their default values?\n\n"
            "This action cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self._params_panel.set_params(SkhashParams())
            self._params_panel.params_changed.emit()
            self._log.append("Parameters reset to defaults")

    def _save_settings(self) -> None:
        """Save current settings to project."""
        if self._project_dir and self._settings:
            save_project_settings(self._project_dir, self._settings)

    def _build_run_settings(self) -> ProjectSettings | None:
        if not self._settings:
            return None

        self._settings.skhash_params = self._params_panel.get_params()
        self._save_settings()
        settings = self._settings

        return ProjectSettings(
            vmodel_paths=list(settings.vmodel_paths),
            skhash_params=SkhashParams.from_dict(settings.skhash_params.to_dict()),
            tt_model_default=settings.tt_model_default,
            tt_model_custom_csv=settings.tt_model_custom_csv,
        )

    def _is_skhash_available(self) -> bool:
        return shutil.which("SKHASH") is not None

    def _log_event_issue(
        self, event_id: str, message: str, warn: bool, title: str
    ) -> None:
        if warn:
            QMessageBox.warning(self, title, message)
        else:
            self._log.append(f"{event_id}: {message}")

    def _prepare_inputs_for_event(
        self, event: Event, run_settings: ProjectSettings, warn: bool
    ) -> SkhashInputs | None:
        if not self._project_dir:
            return None

        project_dir = self._project_dir
        picks_path = project_dir / "picks.csv"
        if not picks_path.exists():
            self._log_event_issue(
                event.event_id, "No picks.csv found.", warn, "No picks"
            )
            return None

        stations_df = self._get_stations_df(event)

        raw_picks = load_picks_df(project_dir)
        raw_picks = raw_picks[
            raw_picks["event_id"].astype(str) == event.event_id
        ].copy()
        raw_picks["phase"] = raw_picks["phase"].str.upper().replace({"": "P"})

        if raw_picks.empty:
            self._log_event_issue(
                event.event_id, "No picks for selected event.", warn, "No picks"
            )
            return None

        try:
            status_df = load_station_status_df(project_dir)
            status_df["event_id"] = status_df["event_id"].astype(str)
            skipped = status_df[
                (status_df["event_id"] == event.event_id)
                & (status_df["is_skipped"] == True)
            ][["network", "station"]].drop_duplicates()
            if not skipped.empty:
                skipped["_skip"] = 1
                raw_picks = raw_picks.merge(
                    skipped, on=["network", "station"], how="left"
                )
                raw_picks = raw_picks[raw_picks["_skip"].isna()].copy()
                raw_picks = raw_picks.drop(columns=["_skip"])
        except Exception:
            pass

        p_picks = raw_picks[raw_picks["phase"] == "P"].copy()
        if p_picks.empty:
            self._log_event_issue(
                event.event_id, "No P picks found.", warn, "No P picks"
            )
            return None

        def to_p_pol(row) -> float:
            pol = str(row.get("polarity", "?")).upper()
            w = float(row.get("polarity_weight", 0.0) or 0.0)
            if pol == "U":
                return w
            if pol == "D":
                return -w
            return 0.0

        picks_df = pd.DataFrame(
            {
                "event_id": p_picks["event_id"].astype(str),
                "network": p_picks["network"].astype(str),
                "station": p_picks["station"].astype(str),
                "channel": p_picks["channel"].astype(str),
                "p_polarity": p_picks.apply(to_p_pol, axis=1),
            }
        )
        picks_df = picks_df[picks_df["p_polarity"] != 0.0].reset_index(drop=True)

        if picks_df.empty:
            self._log_event_issue(
                event.event_id,
                "All picks have unknown polarity.",
                warn,
                "No polarities",
            )
            return None

        if len(picks_df) < self._MIN_P_POLARITIES:
            self._log_event_issue(
                event.event_id,
                f"Only {len(picks_df)} usable P-polarity picks; at least {self._MIN_P_POLARITIES} are required for robust inversion.",
                warn,
                "Insufficient polarities",
            )
            return None

        amp_df = (
            None if self._polarity_only_chk.isChecked() else self._compute_amp_df(event)
        )
        stations_channels_df = self._get_station_channels_df(event)
        fallback_location = "--"

        def normalize_location(series: pd.Series) -> pd.Series:
            values = series.fillna("").astype(str).str.strip()
            return values.map(
                lambda v: fallback_location
                if not v
                else (f"L{v}" if v.isdigit() else v)
            )

        if stations_channels_df.empty:
            channel_loc_df = picks_df[
                ["network", "station", "channel"]
            ].drop_duplicates()
            channel_loc_df["location"] = fallback_location
            self._log.append(
                f"{event.event_id}: StationXML channel locations unavailable; using pick channels with placeholder locations."
            )
        else:
            channel_loc_df = stations_channels_df[
                ["network", "station", "channel", "location"]
            ].drop_duplicates()
            channel_loc_df["location"] = normalize_location(channel_loc_df["location"])

        picks_df = picks_df.merge(
            channel_loc_df,
            on=["network", "station", "channel"],
            how="left",
        )
        picks_df["location"] = normalize_location(picks_df["location"])

        if amp_df is not None and not amp_df.empty:
            amp_df = amp_df.merge(
                channel_loc_df,
                on=["network", "station", "channel"],
                how="left",
            )
            amp_df["location"] = normalize_location(amp_df["location"])

        if (
            run_settings.skhash_params.require_channel_match
            or run_settings.skhash_params.require_location_match
        ):
            if stations_df.empty:
                stations_df = channel_loc_df.copy()
            else:
                stations_df = stations_df.merge(
                    channel_loc_df.drop_duplicates(),
                    on=["network", "station"],
                    how="left",
                )
            if "location" not in stations_df.columns:
                stations_df["location"] = fallback_location
            stations_df["location"] = normalize_location(stations_df["location"])
            if "channel" not in stations_df.columns:
                stations_df["channel"] = ""
            stations_df["channel"] = stations_df["channel"].astype(str)

        return SkhashInputs(
            event=event,
            stations_df=stations_df,
            picks_df=picks_df,
            amp_df=amp_df,
        )

    def _update_data_summary(self) -> None:
        """Update the data summary widget."""
        if not self._project_dir or not self._event:
            self._data_summary.clear()
            return

        try:
            picks_df = load_picks_df(self._project_dir)
            picks_df = picks_df[
                picks_df["event_id"].astype(str) == self._event.event_id
            ]

            # Get amplitude data
            amp_df = self._compute_amp_df()

            # Get stations data
            stations_df = self._get_stations_df()

            self._data_summary.update_summary(
                picks_df=picks_df,
                amp_df=amp_df,
                stations_df=stations_df,
                event=self._event,
                params=self._settings.skhash_params
                if self._settings
                else SkhashParams(),
            )
        except Exception as e:
            self._log.append(f"Error updating summary: {e}")
            self._data_summary.clear()

    def _get_stations_df(self, event: Event | None = None) -> pd.DataFrame:
        """Get stations as DataFrame from self._stations or from StationXML if available."""
        event = event or self._event
        if self._stations:
            return pd.DataFrame(
                [
                    {
                        "network": sc.network,
                        "station": sc.station,
                        "latitude": sc.latitude,
                        "longitude": sc.longitude,
                        "elevation": sc.elevation_m,
                    }
                    for sc in self._stations
                ]
            ).drop_duplicates()

        # Fallback: try to load from StationXML
        if self._project_dir and event:
            try:
                # Look for StationXML file in cache
                inv_dir = self._project_dir / "cache" / "inventories" / event.event_id
                if inv_dir.exists():
                    xml_files = list(inv_dir.glob("*.xml"))
                    if xml_files:
                        from obspy import read_inventory

                        inv = read_inventory(str(xml_files[0]))

                        stations_list = []
                        for network in inv:
                            for station in network:
                                stations_list.append(
                                    {
                                        "network": network.code,
                                        "station": station.code,
                                        "latitude": station.latitude,
                                        "longitude": station.longitude,
                                        "elevation": station.elevation,
                                    }
                                )

                        if stations_list:
                            return pd.DataFrame(stations_list).drop_duplicates()
            except Exception as e:
                self._log.append(f"Could not load StationXML: {e}")
                pass

            # Last resort: extract unique stations from picks without coordinates
            try:
                picks_df = load_picks_df(self._project_dir)
                picks_df = picks_df[picks_df["event_id"].astype(str) == event.event_id]
                if not picks_df.empty:
                    stations_from_picks = picks_df[
                        ["network", "station"]
                    ].drop_duplicates()
                    return stations_from_picks
            except Exception:
                pass

        return pd.DataFrame()

    def _get_station_channels_df(self, event: Event | None = None) -> pd.DataFrame:
        """Get station channels (with location) from memory or StationXML."""
        event = event or self._event
        if self._stations:
            return pd.DataFrame(
                [
                    {
                        "network": sc.network,
                        "station": sc.station,
                        "channel": sc.channel,
                        "location": sc.location or "",
                    }
                    for sc in self._stations
                ]
            ).drop_duplicates()

        if self._project_dir and event:
            try:
                inv_dir = self._project_dir / "cache" / "inventories" / event.event_id
                if inv_dir.exists():
                    xml_files = list(inv_dir.glob("*.xml"))
                    if xml_files:
                        from obspy import read_inventory

                        inv = read_inventory(str(xml_files[0]))
                        channels_list = []
                        for network in inv:
                            for station in network:
                                for channel in station:
                                    channels_list.append(
                                        {
                                            "network": network.code,
                                            "station": station.code,
                                            "channel": channel.code,
                                            "location": channel.location_code or "",
                                        }
                                    )
                        if channels_list:
                            return pd.DataFrame(channels_list).drop_duplicates()
            except Exception as e:
                self._log.append(f"Could not load StationXML channels: {e}")
                pass

        return pd.DataFrame()

    def _compute_amp_df(self, event: Event | None = None) -> pd.DataFrame | None:
        """Compute amplitude ratio DataFrame from picks."""
        event = event or self._event
        if not self._project_dir or not event:
            return None

        try:
            raw_picks = load_picks_df(self._project_dir)
            raw_picks = raw_picks[raw_picks["event_id"].astype(str) == event.event_id]

            # Get P and S amplitudes
            p_amp = raw_picks[raw_picks["phase"].str.upper() == "P"][
                [
                    "event_id",
                    "network",
                    "station",
                    "channel",
                    "signal_amp",
                    "noise_amp",
                    "amp_method",
                    "amp_band_fmin_hz",
                    "amp_band_fmax_hz",
                ]
            ].copy()
            s_amp = raw_picks[raw_picks["phase"].str.upper() == "S"][
                [
                    "event_id",
                    "network",
                    "station",
                    "signal_amp",
                    "noise_amp",
                    "amp_method",
                    "amp_band_fmin_hz",
                    "amp_band_fmax_hz",
                    "s_component",
                ]
            ].copy()

            for c in ["signal_amp", "noise_amp"]:
                p_amp[c] = pd.to_numeric(p_amp[c], errors="coerce")
                s_amp[c] = pd.to_numeric(s_amp[c], errors="coerce")
            for c in ["amp_band_fmin_hz", "amp_band_fmax_hz"]:
                p_amp[c] = pd.to_numeric(p_amp[c], errors="coerce")
                s_amp[c] = pd.to_numeric(s_amp[c], errors="coerce")
            p_amp["amp_method"] = (
                p_amp["amp_method"].astype(str).str.lower().str.strip()
            )
            s_amp["amp_method"] = (
                s_amp["amp_method"].astype(str).str.lower().str.strip()
            )
            s_amp["s_component"] = (
                s_amp["s_component"].astype(str).str.upper().str.strip()
            )

            merged = p_amp.merge(
                s_amp,
                on=["event_id", "network", "station"],
                how="inner",
                suffixes=("_p", "_s"),
            )

            merged = merged.dropna(
                subset=[
                    "signal_amp_p",
                    "noise_amp_p",
                    "signal_amp_s",
                    "noise_amp_s",
                    "amp_band_fmin_hz_p",
                    "amp_band_fmax_hz_p",
                    "amp_band_fmin_hz_s",
                    "amp_band_fmax_hz_s",
                ]
            )

            merged = merged[merged["amp_method_p"].astype(str).str.len() > 0]
            merged = merged[merged["amp_method_s"].astype(str).str.len() > 0]
            merged = merged[
                merged["amp_method_p"].astype(str) == merged["amp_method_s"].astype(str)
            ]

            if merged.empty:
                self._log.append(
                    f"{event.event_id}: No usable amplitude pairs with consistent method."
                )
                return None

            # Enforce identical P/S bandpass per station pair.
            merged = merged[
                (merged["amp_band_fmin_hz_p"] - merged["amp_band_fmin_hz_s"]).abs()
                <= 1e-6
            ]
            merged = merged[
                (merged["amp_band_fmax_hz_p"] - merged["amp_band_fmax_hz_s"]).abs()
                <= 1e-6
            ]

            if merged.empty:
                self._log.append(
                    f"{event.event_id}: No usable amplitude pairs with matching P/S bandpass settings."
                )
                return None

            # Enforce single extraction method and single bandpass across event.
            method_values = sorted(
                {
                    m
                    for m in merged["amp_method_p"]
                    .astype(str)
                    .str.lower()
                    .str.strip()
                    .tolist()
                    if m
                }
            )
            if len(method_values) != 1:
                self._log.append(
                    f"{event.event_id}: Mixed amplitude methods detected ({method_values}); refusing mixed-method ratios."
                )
                return None

            band_values = sorted(
                {
                    (
                        round(float(r["amp_band_fmin_hz_p"]), 6),
                        round(float(r["amp_band_fmax_hz_p"]), 6),
                    )
                    for _, r in merged.iterrows()
                }
            )
            if len(band_values) != 1:
                self._log.append(
                    f"{event.event_id}: Mixed bandpass settings detected ({band_values}); refusing mixed-band amplitude ratios."
                )
                return None

            # Enforce one S-component family across event (SH or H).
            merged = merged[merged["s_component"].astype(str).isin(["SH", "H"])]
            s_comp_values = sorted(
                {
                    s
                    for s in merged["s_component"].astype(str).tolist()
                    if s in {"SH", "H"}
                }
            )
            if len(s_comp_values) != 1:
                self._log.append(
                    f"{event.event_id}: Mixed S components detected ({s_comp_values}); refusing mixed-component amplitude ratios."
                )
                return None

            merged = merged[
                (merged["noise_amp_p"] > 0.0)
                & (merged["noise_amp_s"] > 0.0)
                & (merged["signal_amp_p"] > 0.0)
                & (merged["signal_amp_s"] > 0.0)
            ]

            if merged.empty:
                return None

            # Apply SNR filter
            ratmin = self._settings.skhash_params.ratmin if self._settings else 3.0
            merged["snr_p"] = merged["signal_amp_p"] / merged["noise_amp_p"]
            merged["snr_s"] = merged["signal_amp_s"] / merged["noise_amp_s"]
            merged = merged.replace([float("inf"), float("-inf")], pd.NA)
            merged = merged.dropna(subset=["snr_p", "snr_s"])
            merged = merged[
                (merged["snr_p"] >= ratmin) & (merged["snr_s"] >= ratmin * 0.67)
            ]

            if merged.empty:
                return None

            for c in ["event_id", "network", "station", "channel"]:
                merged[c] = merged[c].astype(str)

            return pd.DataFrame(
                {
                    "event_id": merged["event_id"],
                    "network": merged["network"],
                    "station": merged["station"],
                    "channel": merged["channel"],
                    "noise_p": merged["noise_amp_p"],
                    "noise_s": merged["noise_amp_s"],
                    "amp_p": merged["signal_amp_p"],
                    "amp_s": merged["signal_amp_s"],
                }
            )

        except Exception:
            return None

    def _refresh_enabled(self) -> None:
        """Update run button enabled state."""
        if self._run_in_progress:
            self._run_btn.setEnabled(False)
            self._run_all_btn.setEnabled(False)
            return

        if not self._is_skhash_available():
            self._run_btn.setEnabled(False)
            self._run_all_btn.setEnabled(False)
            self._status_label.setText("SKHASH executable not found in PATH")
            self._status_label.setStyleSheet("color: red;")
            return

        project_dir = self._project_dir
        if project_dir is None or self._settings is None or self._event is None:
            enabled = False
        else:
            enabled = True
            # Check for picks file
            picks_path = project_dir / "picks.csv"
            if not picks_path.exists():
                enabled = False
            else:
                # Also check that we have actual picks for this event
                try:
                    picks_df = load_picks_df(project_dir)
                    event_picks = picks_df[
                        picks_df["event_id"].astype(str) == self._event.event_id
                    ]
                    enabled = len(event_picks) > 0
                except Exception:
                    enabled = False

        self._run_btn.setEnabled(enabled)

        if project_dir is None or self._settings is None or not self._events:
            run_all_enabled = False
        else:
            picks_path = project_dir / "picks.csv"
            run_all_enabled = picks_path.exists()
        self._run_all_btn.setEnabled(bool(run_all_enabled))

        if enabled:
            self._status_label.setText("Ready to run")
            self._status_label.setStyleSheet("color: green;")
        else:
            self._status_label.setText("Load event with picks to run")
            self._status_label.setStyleSheet("color: gray;")

    def _on_run(self) -> None:
        """Run SKHASH."""
        if not self._project_dir or not self._settings or not self._event:
            return

        if not self._is_skhash_available():
            QMessageBox.critical(
                self,
                "SKHASH unavailable",
                "SKHASH executable not found in PATH. Install SKHASH and restart the application.",
            )
            self._refresh_enabled()
            return

        ev = cast(Event, self._event)

        if ev.event_id in self._event_results:
            reply = QMessageBox.question(
                self,
                "Existing focal mechanism",
                "This event already has a focal mechanism on disk.\n\n"
                "Run SKHASH again and create a new result?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        run_settings = self._build_run_settings()
        if run_settings is None:
            return

        inputs = self._prepare_inputs_for_event(ev, run_settings, warn=True)
        if inputs is None:
            return

        project_dir = cast(Path, self._project_dir)

        def work(ctx) -> object:
            ctx.report("Exporting SKHASH inputs...")
            run_dir, control_file = export_skhash_run_dir(
                project_dir,
                inputs.event,
                inputs.stations_df,
                inputs.picks_df,
                inputs.amp_df,
                run_settings,
            )
            ctx.report(f"Launching SKHASH in {run_dir}")
            stdout, stderr = run_skhash(control_file, cwd=run_dir)
            return {"run_dir": str(run_dir), "stdout": stdout, "stderr": stderr}

        self._run_in_progress = True
        self._run_btn.setEnabled(False)
        self._run_all_btn.setEnabled(False)
        self._status_label.setText("Running SKHASH...")
        self._log.append("Starting SKHASH...")

        handle = self._runner.submit(work)
        handle.worker.signals.progress.connect(self._log.append)
        handle.worker.signals.finished.connect(self._on_run_done)
        handle.worker.signals.failed.connect(self._on_run_failed)

    def _on_run_done(self, payload: object) -> None:
        """Handle SKHASH completion."""
        data = cast(dict[str, object], payload)
        run_dir = Path(str(data.get("run_dir", "")))

        self._run_in_progress = False

        self._log.append(f"SKHASH completed: {run_dir}")

        stderr = str(data.get("stderr") or "").strip()
        if stderr:
            self._log.append(f"Stderr: {stderr}")

        # Store the result for this event
        if self._event:
            self._event_results[self._event.event_id] = run_dir
            self._populate_events_table()  # Update table to show "Has Focal Mech"
            self._write_map_csv()

        # Load and display results
        success = self._load_results_from_dir(run_dir)

        if success:
            self._status_label.setText("SKHASH completed successfully")
            self._status_label.setStyleSheet("color: green;")
        else:
            self._status_label.setText("SKHASH failed - check log")
            self._status_label.setStyleSheet("color: red;")
            QMessageBox.warning(
                self, "SKHASH failed", "No results generated. Check the log for errors."
            )

        self._refresh_enabled()

    def _on_run_failed(self, msg: str) -> None:
        """Handle SKHASH failure."""
        self._run_in_progress = False
        self._log.append(f"SKHASH failed: {msg}")
        self._status_label.setText("SKHASH failed")
        self._status_label.setStyleSheet("color: red;")
        QMessageBox.critical(self, "SKHASH failed", msg)
        self._clear_results_display()
        self._refresh_enabled()

    def _on_run_all(self) -> None:
        """Run SKHASH for all qualifying events."""
        if not self._project_dir or not self._settings or not self._events:
            return

        if not self._is_skhash_available():
            QMessageBox.critical(
                self,
                "SKHASH unavailable",
                "SKHASH executable not found in PATH. Install SKHASH and restart the application.",
            )
            self._refresh_enabled()
            return

        run_settings = self._build_run_settings()
        if run_settings is None:
            return

        skip_existing = self._skip_existing_chk.isChecked()
        inputs: list[SkhashInputs] = []
        for event in self._events:
            if skip_existing and event.event_id in self._event_results:
                self._log.append(
                    f"{event.event_id}: Skipping existing focal mechanism."
                )
                continue
            event_inputs = self._prepare_inputs_for_event(
                event, run_settings, warn=False
            )
            if event_inputs is not None:
                inputs.append(event_inputs)

        if not inputs:
            QMessageBox.information(
                self,
                "No qualifying events",
                "No qualifying events found for batch SKHASH.",
            )
            return

        total = len(inputs)
        project_dir = cast(Path, self._project_dir)

        def work(ctx) -> object:
            results: list[dict[str, object]] = []
            for idx, event_inputs in enumerate(inputs, start=1):
                if ctx.cancel.is_cancelled:
                    break
                event_id = event_inputs.event.event_id
                ctx.report(f"[{idx}/{total}] Exporting SKHASH inputs for {event_id}...")
                try:
                    run_dir, control_file = export_skhash_run_dir(
                        project_dir,
                        event_inputs.event,
                        event_inputs.stations_df,
                        event_inputs.picks_df,
                        event_inputs.amp_df,
                        run_settings,
                    )
                    ctx.report(f"[{idx}/{total}] Running SKHASH for {event_id}...")
                    stdout, stderr = run_skhash(control_file, cwd=run_dir)
                    results.append(
                        {
                            "event_id": event_id,
                            "run_dir": str(run_dir),
                            "stdout": stdout,
                            "stderr": stderr,
                        }
                    )
                except Exception as e:
                    results.append(
                        {"event_id": event_id, "error": f"{type(e).__name__}: {e}"}
                    )
            return results

        self._run_in_progress = True
        self._run_btn.setEnabled(False)
        self._run_all_btn.setEnabled(False)
        self._status_label.setText(f"Running SKHASH for {total} events...")
        self._status_label.setStyleSheet("color: green;")
        self._log.append(f"Starting batch SKHASH for {total} events...")

        handle = self._runner.submit(work)
        handle.worker.signals.progress.connect(self._log.append)
        handle.worker.signals.finished.connect(self._on_run_all_done)
        handle.worker.signals.failed.connect(self._on_run_all_failed)

    def _on_run_all_done(self, payload: object) -> None:
        """Handle batch SKHASH completion."""
        self._run_in_progress = False
        results = cast(list[dict[str, object]], payload)

        success = 0
        failed = 0
        for item in results:
            event_id = str(item.get("event_id") or "")
            error = item.get("error")
            if error:
                failed += 1
                self._log.append(f"{event_id}: {error}")
                continue

            run_dir_str = str(item.get("run_dir") or "")
            if event_id and run_dir_str:
                self._event_results[event_id] = Path(run_dir_str)
                success += 1

            stderr = str(item.get("stderr") or "").strip()
            if stderr:
                self._log.append(f"{event_id}: Stderr: {stderr}")

        self._populate_events_table()
        self._write_map_csv()

        if self._event and self._event.event_id in self._event_results:
            self._load_event_results(self._event.event_id)

        if failed == 0:
            self._status_label.setText(f"Batch SKHASH complete: {success} succeeded")
            self._status_label.setStyleSheet("color: green;")
        elif success == 0:
            self._status_label.setText("Batch SKHASH failed - check log")
            self._status_label.setStyleSheet("color: red;")
        else:
            self._status_label.setText(
                f"Batch complete: {success} succeeded, {failed} failed"
            )
            self._status_label.setStyleSheet("color: orange;")

        self._refresh_enabled()

    def _on_run_all_failed(self, msg: str) -> None:
        """Handle batch SKHASH failure."""
        self._run_in_progress = False
        self._log.append(f"Batch SKHASH failed: {msg}")
        self._status_label.setText("Batch SKHASH failed")
        self._status_label.setStyleSheet("color: red;")
        QMessageBox.critical(self, "Batch SKHASH failed", msg)
        self._refresh_enabled()

    def _on_export_pdf(self) -> None:
        """Export beachball as PDF."""
        if self._beachball.get_mechanism() is None:
            return

        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Beachball PDF",
            "focal_mechanism.pdf",
            "PDF Files (*.pdf)",
        )
        if path_str:
            self._beachball.export_pdf(Path(path_str))

    def _on_open_folder(self) -> None:
        """Open results folder in file manager."""
        if self._event and self._event.event_id in self._event_results:
            run_dir = self._event_results[self._event.event_id]
        elif self._results._run_dir is not None:
            run_dir = self._results._run_dir
        else:
            return

        if not run_dir.exists():
            return

        import platform
        import subprocess

        system = platform.system()
        try:
            if system == "Windows":
                subprocess.run(["explorer", str(run_dir)])
            elif system == "Darwin":  # macOS
                subprocess.run(["open", str(run_dir)])
            else:  # Linux
                subprocess.run(["xdg-open", str(run_dir)])
        except Exception:
            pass  # Silently fail if can't open folder
