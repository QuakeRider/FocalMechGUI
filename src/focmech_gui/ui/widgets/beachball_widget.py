"""Beachball widget using matplotlib and obspy."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

if TYPE_CHECKING:
    from matplotlib.axes import Axes


class BeachballWidget(QWidget):
    """Widget displaying focal mechanism beachball."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._strike: float | None = None
        self._dip: float | None = None
        self._rake: float | None = None
        self._quality: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Create matplotlib figure
        self._fig = Figure(figsize=(5, 5), dpi=100)
        self._fig.patch.set_facecolor("white")
        self._canvas = FigureCanvasQTAgg(self._fig)
        layout.addWidget(self._canvas)

        self._ax: Axes | None = None
        self._clear_display()

    def set_mechanism(
        self,
        strike: float,
        dip: float,
        rake: float,
        quality: str | None = None,
        n_acceptable: int | None = None,
        rms: float | None = None,
    ) -> None:
        """Set and display focal mechanism.

        Args:
            strike: Strike angle in degrees
            dip: Dip angle in degrees
            rake: Rake angle in degrees
            quality: Quality rating (A, B, C, etc.)
            n_acceptable: Number of acceptable mechanisms
            rms: RMS misfit of preferred solution
        """
        self._strike = strike
        self._dip = dip
        self._rake = rake
        self._quality = quality

        self._fig.clear()
        self._ax = self._fig.add_subplot(111)
        self._ax.set_aspect("equal")
        self._ax.axis("off")
        self._ax.set_position([0.05, 0.05, 0.7, 0.9])

        try:
            from obspy.imaging.beachball import beach

            # Create beachball
            mt = [strike, dip, rake]
            bball = beach(
                mt,
                linewidth=2,
                facecolor="b",
                bgcolor="w",
                edgecolor="k",
                alpha=1.0,
                nofill=False,
                xy=(0.5, 0.5),
                width=200,
                size=100,
                axes=self._ax,
            )
            self._ax.add_collection(bball)

            # Add parameter text
            text_lines = [
                f"Strike: {strike:.1f}°",
                f"Dip: {dip:.1f}°",
                f"Rake: {rake:.1f}°",
            ]
            if quality:
                text_lines.append(f"Quality: {quality}")
            if n_acceptable is not None:
                text_lines.append(f"Acceptable: {n_acceptable}")
            if rms is not None:
                text_lines.append(f"RMS: {rms:.3f}")

            # Position text in upper right outside the axes
            text_str = "\n".join(text_lines)
            self._fig.text(
                0.98,
                0.98,
                text_str,
                fontsize=10,
                verticalalignment="top",
                horizontalalignment="right",
                bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.8),
            )

            # Set limits
            self._ax.set_xlim(0, 1)
            self._ax.set_ylim(0, 1)

        except Exception:
            # Fallback to simple circle if obspy fails
            self._ax.text(
                0.5,
                0.5,
                f"Strike: {strike:.1f}°\nDip: {dip:.1f}°\nRake: {rake:.1f}°",
                transform=self._ax.transAxes,
                ha="center",
                va="center",
                fontsize=12,
                bbox=dict(boxstyle="circle", facecolor="lightblue"),
            )

        self._canvas.draw()

    def clear(self) -> None:
        """Clear the beachball display."""
        self._strike = None
        self._dip = None
        self._rake = None
        self._quality = None
        self._clear_display()

    def _clear_display(self) -> None:
        """Clear display to empty state."""
        self._fig.clear()
        self._ax = self._fig.add_subplot(111)
        self._ax.set_aspect("equal")
        self._ax.axis("off")
        self._ax.set_position([0.05, 0.05, 0.7, 0.9])

        # Draw placeholder
        circle = plt.Circle(
            (0.5, 0.5), 0.4, fill=False, edgecolor="gray", linestyle="--", linewidth=2
        )
        self._ax.add_patch(circle)

        self._ax.text(
            0.5,
            0.5,
            "No focal mechanism\nRun SKHASH to compute",
            transform=self._ax.transAxes,
            ha="center",
            va="center",
            fontsize=10,
            color="gray",
        )

        self._ax.set_xlim(0, 1)
        self._ax.set_ylim(0, 1)
        self._canvas.draw()

    def export_pdf(self, path: Path) -> None:
        """Export beachball as PDF with editable vector objects.

        Args:
            path: Output PDF file path
        """
        self._fig.savefig(
            path, format="pdf", bbox_inches="tight", facecolor="white", edgecolor="none"
        )

    def get_mechanism(self) -> tuple[float, float, float] | None:
        """Get current mechanism parameters.

        Returns:
            Tuple of (strike, dip, rake) or None if not set
        """
        if self._strike is None:
            return None
        return (self._strike, self._dip, self._rake)


# Import for fallback
try:
    import matplotlib.pyplot as plt
except ImportError:
    plt = None
