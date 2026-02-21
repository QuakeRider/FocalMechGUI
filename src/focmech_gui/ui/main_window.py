from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMainWindow, QTabWidget

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.infra.task_runner import TaskRunner
from focmech_gui.services.project_settings import ProjectSettings
from focmech_gui.ui.tabs.download_tab import DownloadTab
from focmech_gui.ui.tabs.picking_tab import PickingTab
from focmech_gui.ui.tabs.preprocess_tab import PreprocessTab
from focmech_gui.ui.tabs.skhash_tab import SkhashTab


@dataclass
class AppState:
    project_dir: Path
    events: list[Event]
    settings: ProjectSettings
    selected_event: Event | None = None
    stations: list[StationChannel] | None = None
    raw_mseed: Path | None = None
    stationxml: Path | None = None
    base_mseed: Path | None = None


class MainWindow(QMainWindow):
    def __init__(
        self, project_dir: Path, events: list[Event], settings: ProjectSettings
    ) -> None:
        super().__init__()
        self.setWindowTitle("FocMech GUI")
        self.resize(1300, 800)

        self._runner = TaskRunner()
        self._state = AppState(
            project_dir=project_dir, events=events, settings=settings
        )

        self._tabs = QTabWidget()
        self.setCentralWidget(self._tabs)

        self._download_tab = DownloadTab(self._runner)
        self._preprocess_tab = PreprocessTab(self._runner)
        self._picking_tab = PickingTab(self._runner)
        self._skhash_tab = SkhashTab(self._runner)

        self._tabs.addTab(self._download_tab, "Download")
        self._tabs.addTab(self._preprocess_tab, "Preprocess")
        self._tabs.addTab(self._picking_tab, "Picking")
        self._tabs.addTab(self._skhash_tab, "SKHASH")

        self._download_tab.set_context(project_dir, events)

        # Wire cross-tab signals.
        self._download_tab.event_changed.connect(self._on_event_changed)
        self._download_tab.stations_changed.connect(self._on_stations_changed)
        self._download_tab.station_selected.connect(self._on_station_selected)
        self._download_tab.raw_available.connect(self._on_raw_available)

        self._preprocess_tab.base_processed.connect(self._on_base_processed)
        self._preprocess_tab.event_requested.connect(
            self._on_preprocess_event_requested
        )

        self._picking_tab.event_requested.connect(self._on_picking_event_requested)
        self._picking_tab.picks_updated.connect(self._on_picks_updated)

        # Initial tab gating.
        self._update_tabs_enabled()

    def _on_event_changed(self, payload: object) -> None:
        self._state.selected_event = cast(Event | None, payload)

        # Refresh derived state when switching events.
        # Avoid transiently clearing raw/base paths; doing so can disable the current
        # tab and make QTabWidget jump back to the first enabled tab.
        raw_mseed, stationxml, base_mseed = self._cached_inputs_for_selected_event()
        self._state.raw_mseed = raw_mseed
        self._state.stationxml = stationxml
        self._state.base_mseed = base_mseed

        self._preprocess_tab.set_context(
            self._state.project_dir,
            self._state.events,
            self._state.selected_event,
            raw_mseed=self._state.raw_mseed,
            stationxml=self._state.stationxml,
        )
        self._picking_tab.set_context(
            self._state.project_dir,
            self._state.events,
            self._state.selected_event,
            raw_mseed=self._state.raw_mseed,
            base_mseed=self._state.base_mseed,
            stationxml=self._state.stationxml,
            stations=self._state.stations,
        )
        self._skhash_tab.set_context(
            self._state.project_dir,
            self._state.settings,
            self._state.selected_event,
            self._state.stations,
            self._state.events,
        )
        self._update_tabs_enabled()

    def _cached_inputs_for_selected_event(
        self,
    ) -> tuple[Path | None, Path | None, Path | None]:
        ev = self._state.selected_event
        if ev is None:
            return (None, None, None)

        def latest_file(d: Path, pattern: str) -> Path | None:
            if not d.exists():
                return None
            files = sorted(
                d.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True
            )
            return files[0] if files else None

        raw_dir = self._state.project_dir / "cache" / "waveforms" / "raw" / ev.event_id
        inv_dir = self._state.project_dir / "cache" / "inventories" / ev.event_id
        base_dir = (
            self._state.project_dir
            / "cache"
            / "waveforms"
            / "base_processed"
            / ev.event_id
        )

        raw_mseed = latest_file(raw_dir, "*.mseed")
        stationxml = latest_file(inv_dir, "*.xml")
        base_mseed = latest_file(base_dir, "*.mseed")
        return (raw_mseed, stationxml, base_mseed)

    def _on_stations_changed(self, payload: object) -> None:
        self._state.stations = cast(list[StationChannel], payload)
        self._skhash_tab.set_context(
            self._state.project_dir,
            self._state.settings,
            self._state.selected_event,
            self._state.stations,
            self._state.events,
        )
        self._update_tabs_enabled()

    def _on_station_selected(self, network: str, station: str) -> None:
        # Channel choice is refined later; for now just station-level.
        self._picking_tab.set_station(network, station)

    def _on_raw_available(self, payload: object) -> None:
        d = cast(dict[str, str], payload)
        self._state.raw_mseed = Path(d["raw_mseed"])
        self._state.stationxml = Path(d["stationxml"])
        self._preprocess_tab.set_context(
            self._state.project_dir,
            self._state.events,
            self._state.selected_event,
            raw_mseed=self._state.raw_mseed,
            stationxml=self._state.stationxml,
        )
        # Allow viewing raw before preprocessing.
        self._picking_tab.set_context(
            self._state.project_dir,
            self._state.events,
            self._state.selected_event,
            raw_mseed=self._state.raw_mseed,
            base_mseed=self._state.base_mseed,
            stationxml=self._state.stationxml,
            stations=self._state.stations,
        )
        self._update_tabs_enabled()

    def _on_base_processed(self, payload: object) -> None:
        self._state.base_mseed = Path(str(payload))
        self._picking_tab.set_context(
            self._state.project_dir,
            self._state.events,
            self._state.selected_event,
            raw_mseed=self._state.raw_mseed,
            base_mseed=self._state.base_mseed,
            stationxml=self._state.stationxml,
            stations=self._state.stations,
        )
        self._update_tabs_enabled()

    def _on_picking_event_requested(self, event_id: str) -> None:
        self._select_event_without_tab_bounce(event_id)

    def _on_preprocess_event_requested(self, event_id: str) -> None:
        self._select_event_without_tab_bounce(event_id)

    def _select_event_without_tab_bounce(self, event_id: str) -> None:
        """Select an event from a non-Download tab without switching tabs.

        Selecting an event temporarily clears raw/base state, which can disable
        the current tab and cause QTabWidget to jump back to the first enabled tab.
        We restore the previously active tab on the next event loop tick if it is
        still enabled.
        """
        prev_idx = int(self._tabs.currentIndex())
        self._download_tab.select_event(event_id)

        def restore() -> None:
            if self._tabs.isTabEnabled(prev_idx):
                self._tabs.setCurrentIndex(prev_idx)

        QTimer.singleShot(0, restore)

    def _on_picks_updated(self) -> None:
        # Picking updates affect SKHASH gating.
        self._update_tabs_enabled()

    def _update_tabs_enabled(self) -> None:
        # All tabs are always enabled.
        for i in range(self._tabs.count()):
            self._tabs.setTabEnabled(i, True)
