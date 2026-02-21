"""Velocity model plot widget using pyqtgraph."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

if TYPE_CHECKING:
    from focmech_gui.services.tt_models import VelocityLayer


class VelocityModelPlot(QWidget):
    """Widget displaying depth-velocity profile."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        pg.setConfigOptions(antialias=True)

        self._layers: list[VelocityLayer] = []
        self._event_depth: float | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._plot = pg.PlotWidget()
        self._plot.showGrid(x=True, y=True, alpha=0.2)
        self._plot.setLabel("left", "Depth", units="km")
        self._plot.setLabel("bottom", "Velocity", units="km/s")
        self._plot.getPlotItem().getAxis("left").setStyle(showValues=True)
        self._plot.getPlotItem().getAxis("bottom").setStyle(showValues=True)
        self._plot.setMouseEnabled(x=True, y=True)
        self._plot.invertY(True)  # Depth increases downward

        layout.addWidget(self._plot)

        self._vp_curve: pg.PlotDataItem | None = None
        self._vs_curve: pg.PlotDataItem | None = None
        self._layer_lines: list[pg.InfiniteLine] = []
        self._event_depth_line: pg.InfiniteLine | None = None

        self._legend = self._plot.addLegend(offset=(10, 10))

    def set_model(self, layers: list[VelocityLayer]) -> None:
        """Set velocity model and update plot.

        Args:
            layers: List of VelocityLayer tuples (depth_km, vp_km_s, vs_km_s, density)
        """
        self._layers = sorted(layers, key=lambda x: x.depth_km)
        self._update_plot()

    def load_tvel(self, tvel_path: Path) -> None:
        """Load velocity model from TVEL file."""
        from focmech_gui.services.tt_models import parse_tvel

        layers = parse_tvel(tvel_path)
        self.set_model(layers)

    def set_event_depth(self, depth_km: float | None) -> None:
        """Display event depth as horizontal line.

        Args:
            depth_km: Event depth in km, or None to clear
        """
        self._event_depth = depth_km

        # Remove existing line
        if self._event_depth_line is not None:
            self._plot.removeItem(self._event_depth_line)
            self._event_depth_line = None

        # Add new line if depth provided
        if depth_km is not None:
            self._event_depth_line = pg.InfiniteLine(
                pos=depth_km,
                angle=0,  # Horizontal
                movable=False,
                pen=pg.mkPen((255, 50, 50), width=2, style=Qt.DotLine),
                label="Event",
                labelOpts={"position": 0.9, "color": (255, 50, 50)},
            )
            self._plot.addItem(self._event_depth_line)

    def clear(self) -> None:
        """Clear the plot."""
        self._layers = []
        self._event_depth = None
        self._update_plot()
        if self._event_depth_line is not None:
            self._plot.removeItem(self._event_depth_line)
            self._event_depth_line = None

    def _update_plot(self) -> None:
        """Update plot with current layers."""
        self._plot.clear()
        self._layer_lines = []
        self._legend = self._plot.addLegend(offset=(10, 10))

        if not self._layers:
            return

        # Get the depth range explicitly defined in the model
        # Filter out very deep layers (below 200 km) that are just for reference
        explicit_layers = [l for l in self._layers if l.depth_km <= 200]
        if not explicit_layers:
            explicit_layers = self._layers[:5]  # Take first 5 layers if all deep

        max_explicit_depth = max(l.depth_km for l in explicit_layers)
        min_depth = 0

        # Create step-function data for Vp and Vs (only for explicit layers)
        depths = []
        vps = []
        vss = []

        # Build step function: constant velocity within each layer
        for i, layer in enumerate(explicit_layers):
            depths.append(layer.depth_km)
            vps.append(layer.vp_km_s)
            vss.append(layer.vs_km_s)

            # Add step: same velocity at next layer's depth
            if i < len(explicit_layers) - 1:
                depths.append(explicit_layers[i + 1].depth_km)
                vps.append(layer.vp_km_s)
                vss.append(layer.vs_km_s)

        # Convert to numpy arrays
        depths_arr = np.array(depths)
        vps_arr = np.array(vps)
        vss_arr = np.array(vss)

        # Plot Vp (blue)
        self._vp_curve = self._plot.plot(
            vps_arr, depths_arr, pen=pg.mkPen((0, 100, 200), width=2), name="Vp"
        )

        # Plot Vs (green)
        self._vs_curve = self._plot.plot(
            vss_arr, depths_arr, pen=pg.mkPen((0, 150, 50), width=2), name="Vs"
        )

        # Add layer boundary lines (only for explicit layers)
        for layer in explicit_layers[1:]:  # Skip first (surface)
            line = pg.InfiniteLine(
                pos=layer.depth_km,
                angle=0,
                movable=False,
                pen=pg.mkPen((150, 150, 150), width=1, style=Qt.DotLine),
            )
            self._plot.addItem(line)
            self._layer_lines.append(line)

        # Restore event depth line if set
        if self._event_depth is not None:
            self.set_event_depth(self._event_depth)

        # Set fixed Y-axis range to show only explicit model depths
        # Add small padding for visibility
        y_max = max_explicit_depth * 1.1  # 10% padding
        self._plot.setYRange(0, y_max, padding=0)
