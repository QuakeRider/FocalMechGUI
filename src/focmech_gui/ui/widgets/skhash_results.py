"""SKHASH results viewer widget."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from focmech_gui.ui.widgets.beachball_widget import BeachballWidget

if TYPE_CHECKING:
    pass


class SkhashResultsWidget(QWidget):
    """Widget displaying SKHASH results with beachball and numeric values."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._run_dir: Path | None = None

        layout = QHBoxLayout(self)
        layout.setSpacing(12)

        # Left: Beachball
        left = QVBoxLayout()
        self._beachball = BeachballWidget()
        left.addWidget(self._beachball)

        # Export button below beachball
        self._export_btn = QPushButton("Export PDF")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export)
        left.addWidget(self._export_btn)

        layout.addLayout(left, 2)

        # Right: Numeric results
        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Focal Mechanism</b>"))

        # Results grid
        self._strike_label = QLabel("Strike: --")
        self._dip_label = QLabel("Dip: --")
        self._rake_label = QLabel("Rake: --")
        self._quality_label = QLabel("Quality: --")
        self._n_acceptable_label = QLabel("Acceptable: --")
        self._rms_label = QLabel("RMS: --")

        right.addWidget(self._strike_label)
        right.addWidget(self._dip_label)
        right.addWidget(self._rake_label)
        right.addWidget(self._quality_label)
        right.addWidget(self._n_acceptable_label)
        right.addWidget(self._rms_label)

        right.addStretch()

        # Open results folder button
        self._open_folder_btn = QPushButton("Open Results Folder")
        self._open_folder_btn.setEnabled(False)
        self._open_folder_btn.clicked.connect(self._on_open_folder)
        right.addWidget(self._open_folder_btn)

        layout.addLayout(right, 1)

    def load_results(self, run_dir: Path) -> bool:
        """Load and display SKHASH results.

        Args:
            run_dir: Directory containing SKHASH output files

        Returns:
            True if results loaded successfully, False otherwise
        """
        self._run_dir = run_dir

        # Parse mech_preferred.csv
        preferred_path = run_dir / "mech_preferred.csv"
        acceptable_path = run_dir / "mech_acceptable.csv"

        if not preferred_path.exists():
            self.clear()
            return False

        try:
            df = pd.read_csv(preferred_path)
            if df.empty:
                self.clear()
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

            self._export_btn.setEnabled(True)
            self._open_folder_btn.setEnabled(True)

            return True

        except Exception:
            self.clear()
            return False

    def clear(self) -> None:
        """Clear results display."""
        self._run_dir = None
        self._beachball.clear()
        self._strike_label.setText("Strike: --")
        self._dip_label.setText("Dip: --")
        self._rake_label.setText("Rake: --")
        self._quality_label.setText("Quality: --")
        self._n_acceptable_label.setText("Acceptable: --")
        self._rms_label.setText("RMS: --")
        self._export_btn.setEnabled(False)
        self._open_folder_btn.setEnabled(False)

    def _on_export(self) -> None:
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
        if self._run_dir is None or not self._run_dir.exists():
            return

        import platform
        import subprocess

        system = platform.system()
        try:
            if system == "Windows":
                subprocess.run(["explorer", str(self._run_dir)])
            elif system == "Darwin":  # macOS
                subprocess.run(["open", str(self._run_dir)])
            else:  # Linux
                subprocess.run(["xdg-open", str(self._run_dir)])
        except Exception:
            pass  # Silently fail if can't open folder
