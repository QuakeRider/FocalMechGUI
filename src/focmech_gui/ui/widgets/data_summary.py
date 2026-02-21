"""Input data summary widget for SKHASH."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from focmech_gui.domain.event import Event
    from focmech_gui.services.project_settings import SkhashParams


class DataSummaryWidget(QWidget):
    """Widget displaying summary of input data for SKHASH."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setSpacing(8)

        # Title
        title = QLabel("<b>Input Data Summary</b>")
        self._main_layout.addWidget(title)

        # Grid for data counts
        grid = QGridLayout()
        grid.setSpacing(8)

        # Row 0: P polarities
        grid.addWidget(QLabel("P polarities:"), 0, 0)
        self._p_pol_label = QLabel("0")
        grid.addWidget(self._p_pol_label, 0, 1)
        self._p_pol_status = QLabel("")
        grid.addWidget(self._p_pol_status, 0, 2)

        # Row 1: S/P amplitude ratios
        self._sp_ratio_title = QLabel("S/P ratios:")
        grid.addWidget(self._sp_ratio_title, 1, 0)
        self._sp_ratio_label = QLabel("0")
        grid.addWidget(self._sp_ratio_label, 1, 1)
        self._sp_ratio_status = QLabel("")
        grid.addWidget(self._sp_ratio_status, 1, 2)

        # Row 2: Stations with data
        grid.addWidget(QLabel("Stations:"), 2, 0)
        self._stations_label = QLabel("0")
        grid.addWidget(self._stations_label, 2, 1)

        # Row 3: Azimuthal gap
        grid.addWidget(QLabel("Azimuthal gap:"), 3, 0)
        self._agap_label = QLabel("N/A")
        grid.addWidget(self._agap_label, 3, 1)
        self._agap_status = QLabel("")
        grid.addWidget(self._agap_status, 3, 2)

        # Row 4: Max distance
        grid.addWidget(QLabel("Max distance:"), 4, 0)
        self._dist_label = QLabel("N/A")
        grid.addWidget(self._dist_label, 4, 1)

        self._main_layout.addLayout(grid)

        # Status message
        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        self._main_layout.addWidget(self._status_label)

        self._main_layout.addStretch()

    def update_summary(
        self,
        picks_df: pd.DataFrame,
        amp_df: pd.DataFrame | None,
        stations_df: pd.DataFrame,
        event: Event,
        params: SkhashParams,
    ) -> None:
        """Update data summary display.

        Args:
            picks_df: DataFrame with picks (event_id, network, station, phase, polarity)
            amp_df: DataFrame with amplitude ratios (may be None)
            stations_df: DataFrame with station locations
            event: Event object with location info
            params: Current SKHASH parameters for thresholds
        """
        # Initialize variables that will be used in status message
        p_total = 0
        max_gap = 360.0

        # Count P polarities (U or D, exclude ?)
        if not picks_df.empty and "phase" in picks_df.columns:
            p_picks = picks_df[picks_df["phase"].str.upper() == "P"]
            polarities = p_picks["polarity"].str.upper()
            p_up = (polarities == "U").sum()
            p_down = (polarities == "D").sum()
            p_total = p_up + p_down
            self._p_pol_label.setText(f"{p_total} ({p_up}↑ {p_down}↓)")

            # Color code: <8 red, 8-12 yellow, >12 green
            if p_total < 8:
                self._p_pol_status.setText("⚠️ Low")
                self._p_pol_status.setStyleSheet("color: red;")
            elif p_total < 12:
                self._p_pol_status.setText("⚡ Marginal")
                self._p_pol_status.setStyleSheet("color: orange;")
            else:
                self._p_pol_status.setText("✓ Good")
                self._p_pol_status.setStyleSheet("color: green;")
        else:
            self._p_pol_label.setText("0")
            self._p_pol_status.setText("⚠️ None")
            self._p_pol_status.setStyleSheet("color: red;")

        # Count S/P amplitude ratios
        if amp_df is not None and not amp_df.empty:
            n_ratios = len(amp_df)
            self._sp_ratio_label.setText(str(n_ratios))
            if n_ratios < 3:
                self._sp_ratio_status.setText("⚠️ Low")
                self._sp_ratio_status.setStyleSheet("color: orange;")
            else:
                self._sp_ratio_status.setText("✓ Good")
                self._sp_ratio_status.setStyleSheet("color: green;")
        else:
            self._sp_ratio_label.setText("0")
            self._sp_ratio_status.setText("(Optional)")
            self._sp_ratio_status.setStyleSheet("color: gray;")

        # Station count
        n_stations = len(stations_df.drop_duplicates(subset=["network", "station"]))
        self._stations_label.setText(str(n_stations))

        # Calculate azimuthal gap and distances if we have data
        if not stations_df.empty and hasattr(event, "latitude"):
            try:
                from obspy.geodetics import gps2dist_azimuth

                # Get event location
                ev_lat = float(event.latitude)
                ev_lon = float(event.longitude)

                # Calculate azimuths and distances
                azimuths = []
                distances = []

                for _, sta in stations_df.iterrows():
                    try:
                        sta_lat = float(sta.get("latitude", sta.get("lat", 0)))
                        sta_lon = float(sta.get("longitude", sta.get("lon", 0)))
                        dist, az, _ = gps2dist_azimuth(ev_lat, ev_lon, sta_lat, sta_lon)
                        azimuths.append(az)
                        distances.append(dist / 1000)  # Convert to km
                    except (ValueError, TypeError):
                        continue

                if azimuths:
                    # Calculate azimuthal gap
                    sorted_az = sorted(azimuths)
                    gaps = []
                    for i in range(len(sorted_az)):
                        if i == len(sorted_az) - 1:
                            gap = 360 - sorted_az[i] + sorted_az[0]
                        else:
                            gap = sorted_az[i + 1] - sorted_az[i]
                        gaps.append(gap)
                    max_gap = max(gaps) if gaps else 360.0

                    self._agap_label.setText(f"{max_gap:.1f}°")
                    if max_gap > 180:
                        self._agap_status.setText("⚠️ High")
                        self._agap_status.setStyleSheet("color: red;")
                    elif max_gap > params.max_agap:
                        self._agap_status.setText("⚡ Marginal")
                        self._agap_status.setStyleSheet("color: orange;")
                    else:
                        self._agap_status.setText("✓ Good")
                        self._agap_status.setStyleSheet("color: green;")
                else:
                    self._agap_label.setText("N/A")
                    self._agap_status.setText("")

                if distances:
                    max_dist = max(distances)
                    self._dist_label.setText(f"{max_dist:.1f} km")
                else:
                    self._dist_label.setText("N/A")

            except Exception:
                self._agap_label.setText("N/A")
                self._dist_label.setText("N/A")
        else:
            self._agap_label.setText("N/A")
            self._dist_label.setText("N/A")

        # Overall status message
        if p_total < 8:
            self._status_label.setText(
                "<span style='color: red;'>⚠️ Insufficient P polarities. "
                "Need at least 8 for reliable focal mechanism.</span>"
            )
        elif n_stations == 0:
            self._status_label.setText(
                "<span style='color: red;'>⚠️ No station data available. "
                "Cannot compute azimuthal coverage.</span>"
            )
        elif max_gap > 180:
            self._status_label.setText(
                "<span style='color: orange;'>⚡ Large azimuthal gap. "
                "May have poor constraint on one nodal plane.</span>"
            )
        else:
            self._status_label.setText(
                "<span style='color: green;'>✓ Data quality looks good for SKHASH.</span>"
            )

    def clear(self) -> None:
        """Clear all summary data."""
        self._p_pol_label.setText("0")
        self._p_pol_status.setText("")
        self._sp_ratio_label.setText("0")
        self._sp_ratio_status.setText("")
        self._stations_label.setText("0")
        self._agap_label.setText("N/A")
        self._agap_status.setText("")
        self._dist_label.setText("N/A")
        self._status_label.setText("Load event and picks to see summary.")

    def set_polarity_only(self, enabled: bool) -> None:
        """Show/hide S/P amplitude ratio row."""
        visible = not enabled
        self._sp_ratio_title.setVisible(visible)
        self._sp_ratio_label.setVisible(visible)
        self._sp_ratio_status.setVisible(visible)
